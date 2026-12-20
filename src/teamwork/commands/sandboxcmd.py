"""The `sandbox` command family: probe runtimes and run one command in a jail."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from .. import sandbox
from ..engine import project_of, project_root
from ..names import safe_component


def _selected(args: argparse.Namespace) -> sandbox.BackendInfo:
    try:
        return sandbox.select_backend(str(getattr(args, "backend", "auto") or "auto"))
    except sandbox.SandboxUnavailable as exc:
        print(f"teamwork: {exc}", file=sys.stderr)
        raise SystemExit(2) from None


def cmd_probe(args: argparse.Namespace) -> int:
    infos = sandbox.probe_backends()
    try:
        best = sandbox.select_backend(str(getattr(args, "backend", "auto") or "auto"))
        best_name = best.name
        exit_code = 0
    except sandbox.SandboxUnavailable as exc:
        best_name = ""
        exit_code = 2
        if getattr(args, "backend", "auto") not in ("", "auto"):
            print(f"teamwork: {exc}", file=sys.stderr)
        else:
            print(f"teamwork: {exc}", file=sys.stderr)
    if getattr(args, "as_json", False):
        print(
            json.dumps(
                {
                    "best": best_name,
                    "backends": [info.to_dict() for info in infos],
                },
                sort_keys=True,
            )
        )
        return exit_code
    if best_name:
        chosen = next(info for info in infos if info.name == best_name)
        print(
            f"best={chosen.name} isolation={chosen.isolation} rootless={str(chosen.rootless).lower()}"
        )
    else:
        print("best=none")
    for info in infos:
        state = "available" if info.available else "unavailable"
        detail = (info.version if info.available else info.reason) or info.reason or info.version
        print(f"- {info.name:16s} {info.isolation:9s} {state:11s} {detail}")
    print(
        "# containers share the host kernel; use a microVM (Kata/gVisor) for hostile code",
        file=sys.stderr,
    )
    return exit_code


def _plan(args: argparse.Namespace) -> sandbox.SandboxPlan:
    backend = _selected(args)
    worktree = Path(getattr(args, "worktree", "") or Path.cwd()).resolve()
    if not worktree.is_dir():
        print(f"teamwork: worktree not found: {worktree}", file=sys.stderr)
        raise SystemExit(2)
    state = Path(
        getattr(args, "state", "") or (worktree.parent / f".{worktree.name}.sandbox")
    ).resolve()
    command = list(getattr(args, "command", []) or [])
    if command and command[0] == "--":
        command = command[1:]
    if not command:
        print("teamwork: sandbox run needs a command after `--`", file=sys.stderr)
        raise SystemExit(2)
    return sandbox.plan_for(
        backend.name,
        worktree,
        state,
        command,
        image=str(getattr(args, "image", "") or sandbox.DEFAULT_IMAGE),
        env=dict(os.environ),
        allow_env=tuple(getattr(args, "allow_env", []) or []),
        network=str(getattr(args, "network", "") or sandbox.DEFAULT_NETWORK),
        name=f"teamwork-{safe_component(worktree.name)}-{os.getpid()}",
        memory=str(getattr(args, "memory", "") or sandbox.DEFAULT_MEMORY),
        cpus=str(getattr(args, "cpus", "") or sandbox.DEFAULT_CPUS),
        pids=int(getattr(args, "pids", 0) or sandbox.DEFAULT_PIDS),
    )


def cmd_run(args: argparse.Namespace) -> int:
    plan = _plan(args)
    if getattr(args, "dry_run", False):
        if getattr(args, "as_json", False):
            print(json.dumps(plan.to_dict(), sort_keys=True))
        else:
            print(" ".join(shlex.quote(part) for part in plan.argv))
            for note in plan.notes:
                print(f"# {note}", file=sys.stderr)
        return 0
    state = Path(plan.state)
    (state / "home").mkdir(parents=True, exist_ok=True)
    try:
        done = subprocess.run(
            list(plan.argv),
            cwd=plan.worktree,
            check=False,
            timeout=1800,
        )
    except subprocess.TimeoutExpired:
        if plan.backend in sandbox.RUNTIMES and "--name" in plan.argv:
            name_idx = plan.argv.index("--name") + 1
            if name_idx < len(plan.argv):
                try:
                    subprocess.run(
                        [plan.argv[0], "rm", "-f", plan.argv[name_idx]],
                        capture_output=True,
                        check=False,
                        timeout=15,
                    )
                except (OSError, subprocess.SubprocessError):
                    pass
        print(f"teamwork: {plan.backend} run timed out after 1800s", file=sys.stderr)
        return 124
    except OSError as exc:
        print(f"teamwork: could not start {plan.backend}: {exc}", file=sys.stderr)
        return 2
    return int(done.returncode)


def cmd_bootstrap(args: argparse.Namespace) -> int:
    plan = sandbox.bootstrap_plan(
        str(getattr(args, "backend", "auto") or "auto"),
        offline=str(getattr(args, "offline", "") or ""),
        vm_image=str(getattr(args, "vm_image", "") or ""),
    )
    as_json = bool(getattr(args, "as_json", False))
    if not as_json:
        print(
            f"system={plan.system} backend={plan.backend} requires_admin={str(plan.requires_admin).lower()}"
        )
        for command in plan.commands:
            print("  " + " ".join(shlex.quote(part) for part in command))
        for note in plan.notes:
            print(f"# {note}")
        if plan.manual_url:
            print(f"# manual installer: {plan.manual_url}")
    if not getattr(args, "yes", False):
        if as_json:
            print(json.dumps(plan.to_dict(), sort_keys=True))
        print(
            "# dry run: nothing was installed. Re-run with --yes to execute these commands.",
            file=sys.stderr,
        )
        return 0
    verdict = sandbox.run_bootstrap(plan)
    if as_json:
        combined = {**plan.to_dict(), "ok": verdict["ok"], "results": verdict["results"]}
        print(json.dumps(combined, sort_keys=True))
    else:
        for row in verdict["results"]:
            print(f"# {row['code']}: {' '.join(shlex.quote(part) for part in row['argv'])}")
            if row.get("output"):
                print(f"  {row['output']}")
    return 0 if verdict["ok"] else 2


def cmd_agent_auth(args: argparse.Namespace) -> int:
    """Log one hosted agent container into its provider, once, into the team volume."""
    root = project_root(args)
    project = project_of(root)
    image = str(getattr(args, "image", "") or sandbox.AGENT_IMAGE)
    requested = str(getattr(args, "backend", "") or "auto")
    try:
        backend = sandbox.backend_for(requested)
    except sandbox.SandboxUnavailable as exc:
        print(f"teamwork: {exc}", file=sys.stderr)
        return 2
    runtime = sandbox.runtime_binary(backend.name)
    if not shutil.which(runtime) and not Path(runtime).is_file():
        print(
            f"teamwork: {backend.name} is not on PATH; agent-container needs Podman or Docker",
            file=sys.stderr,
        )
        return 2
    if getattr(args, "build", False):
        try:
            built = subprocess.run(
                [runtime, "build", "-f", "Dockerfile.agent", "-t", image, "."],
                cwd=str(project),
                check=False,
                timeout=1800,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            print(f"teamwork: could not build agent image: {exc}", file=sys.stderr)
            return 2
        if built.returncode != 0:
            return built.returncode
    try:
        inspected = subprocess.run(
            [runtime, "image", "inspect", image],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        inspected = subprocess.CompletedProcess([], 1, "", "")
    if inspected.returncode != 0:
        print(
            f"teamwork: image {image!r} is not built. Run:\n"
            f"  cd {project} && {backend.name} build -f Dockerfile.agent -t {image} .\n"
            "or re-run with --build.",
            file=sys.stderr,
        )
        return 2
    auth = root / "Runtime" / "AgentAuth"
    auth.mkdir(parents=True, exist_ok=True)
    identity = (
        ["--userns=keep-id"] if backend.name == "podman" else ["--init", *sandbox._user_flag()]
    )
    command = [
        runtime,
        "run",
        "--rm",
        "-it",
        *identity,
        "--name",
        f"teamwork-agent-auth-{os.getpid()}",
        "--network",
        "bridge",
        "--read-only",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        "--tmpfs",
        "/tmp",
        "--tmpfs",
        "/run",
        "--mount",
        f"type=bind,source={auth},target=/state/home",
        "-e",
        "HOME=/state/home",
        "-w",
        "/state/home",
        image,
        "opencode",
        "auth",
        "login",
    ]
    if getattr(args, "dry_run", False):
        print(" ".join(shlex.quote(part) for part in command))
        return 0
    try:
        done = subprocess.run(command, check=False, timeout=1800)
    except subprocess.TimeoutExpired:
        print("teamwork: auth container timed out after 1800s", file=sys.stderr)
        return 124
    except OSError as exc:
        print(f"teamwork: could not start the auth container: {exc}", file=sys.stderr)
        return 2
    return int(done.returncode)


def cmd_sandbox(args: argparse.Namespace) -> int:
    verb = str(getattr(args, "sandbox_command", "") or "")
    if verb == "probe":
        return cmd_probe(args)
    if verb == "run":
        return cmd_run(args)
    if verb == "bootstrap":
        return cmd_bootstrap(args)
    if verb == "auth":
        return cmd_agent_auth(args)
    if verb == "status":
        return cmd_lane_status(args)
    if verb == "stop":
        return cmd_lane_stop(args)
    if verb == "exec":
        return cmd_lane_exec(args)
    print(f"teamwork: unknown sandbox command {verb!r}", file=sys.stderr)
    return 2


def _lane_record(root: Path, lane: str) -> dict | None:
    path = root / "Runtime" / "Lanes" / f"{safe_component(lane)}.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _lane_error(args: argparse.Namespace, lane: str, message: str) -> int:
    if getattr(args, "as_json", False):
        print(json.dumps({"ok": False, "lane": lane, "error": message}))
    else:
        print(message, file=sys.stderr)
    return 2


def _lane_session(
    args: argparse.Namespace, root: Path, lane: str
) -> tuple[sandbox.SandboxBackend, sandbox.SandboxSession, dict] | int:
    record = _lane_record(root, lane)
    if record is None:
        return _lane_error(args, lane, f"unknown lane {lane}")
    backend_name = str(record.get("sandbox_backend") or "")
    if not backend_name:
        return _lane_error(args, lane, "lane has no sandbox session")
    container = str(record.get("sandbox_container") or "")
    if not container:
        container = sandbox.container_name(root.name, lane)
    try:
        backend = sandbox.backend_for(backend_name)
    except sandbox.SandboxUnavailable as exc:
        return _lane_error(args, lane, str(exc))
    session = sandbox.SandboxSession(
        backend=backend.name,
        isolation=sandbox.ISOLATION.get(backend.name, "container"),
        container=container,
        lane=lane,
        worktree="",
        state=str(record.get("sandbox_state") or ""),
        image="",
        network=sandbox.DEFAULT_NETWORK,
    )
    return backend, session, record


def cmd_lane_status(args: argparse.Namespace) -> int:
    lane = str(getattr(args, "lane", "") or "")
    resolved = _lane_session(args, project_root(args), lane)
    if isinstance(resolved, int):
        return resolved
    backend, session, record = resolved
    try:
        status = backend.status(session)
    except (sandbox.SandboxExecError, ValueError, OSError) as exc:
        return _lane_error(args, lane, str(exc))
    if getattr(args, "as_json", False):
        print(
            json.dumps(
                {
                    "ok": True,
                    "lane": lane,
                    "backend": backend.name,
                    "container": session.container,
                    "state": status.state,
                    "exit_code": status.exit_code,
                    "state_dir": str(record.get("sandbox_state") or ""),
                }
            )
        )
        return 0
    print(f"{lane} {backend.name} {session.container} {status.state}")
    return 0


def cmd_lane_stop(args: argparse.Namespace) -> int:
    lane = str(getattr(args, "lane", "") or "")
    resolved = _lane_session(args, project_root(args), lane)
    if isinstance(resolved, int):
        return resolved
    backend, session, _record = resolved
    try:
        stopped = backend.stop(session)
    except (sandbox.SandboxExecError, ValueError, OSError) as exc:
        return _lane_error(args, lane, str(exc))
    if getattr(args, "as_json", False):
        print(
            json.dumps(
                {
                    "ok": True,
                    "lane": lane,
                    "container": session.container,
                    "stopped": stopped,
                }
            )
        )
        return 0
    print(f"{lane} {session.container} {'removed' if stopped else 'absent'}")
    return 0


def _project_exec_allowlist(root: Path) -> tuple[str, ...]:
    names: list[str] = []
    try:
        data = json.loads((root / "Settings.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if isinstance(data, dict):
        raw = data.get("SandboxExecEnvAllowlist")
        if isinstance(raw, list):
            names.extend(str(name) for name in raw)
    override = os.environ.get("TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST", "")
    names.extend(part.strip() for part in override.split(",") if part.strip())
    return tuple(names)


def _parse_exec_env(values: list[str]) -> dict[str, str]:
    pairs: dict[str, str] = {}
    for item in values:
        if "=" not in item:
            raise ValueError("--env must be NAME=VALUE")
        name, value = item.split("=", 1)
        pairs[name] = value
    return pairs


def cmd_lane_exec(args: argparse.Namespace) -> int:
    lane = str(getattr(args, "lane", "") or "")
    root = project_root(args)
    timeout = int(getattr(args, "timeout", 900) or 0)
    if timeout < 1 or timeout > 3600:
        return _lane_error(args, lane, "timeout must be an integer from 1 to 3600 seconds")
    command = list(getattr(args, "command", []) or [])
    if not command or command[0] != "--":
        return _lane_error(args, lane, "sandbox exec needs `--` before the command")
    command = command[1:]
    if not command:
        return _lane_error(args, lane, "sandbox exec needs a command after `--`")
    try:
        pairs = _parse_exec_env(list(getattr(args, "env", []) or []))
    except ValueError as exc:
        return _lane_error(args, lane, str(exc))
    allowlist = _project_exec_allowlist(root)
    try:
        env = sandbox.validate_exec_env(pairs, allowlist)
    except sandbox.SandboxEnvDenied as exc:
        return _lane_error(args, lane, str(exc))
    try:
        with sandbox.exec_lock(root, lane):
            resolved = _lane_session(args, root, lane)
            if isinstance(resolved, int):
                return resolved
            backend, session, _record = resolved
            result = backend.exec(
                session,
                command,
                timeout=float(timeout),
                env=env,
                allowlist=allowlist,
            )
    except sandbox.SandboxExecLocked as exc:
        return _lane_error(args, lane, str(exc))
    except (sandbox.SandboxExecError, ValueError, OSError) as exc:
        return _lane_error(args, lane, str(exc))
    if result.timed_out and result.cleanup != sandbox.EXEC_CLEANUP_STOPPED:
        reason = result.cleanup or sandbox.EXEC_CLEANUP_STOP_FAILED
        return _lane_error(
            args,
            lane,
            f"exec timed out after {timeout}s and cleanup is {reason}",
        )
    if getattr(args, "as_json", False):
        print(
            json.dumps(
                {
                    "ok": result.exit_code == 0 and not result.timed_out,
                    "lane": lane,
                    "exit_code": result.exit_code,
                    "timed_out": result.timed_out,
                    "stdout": result.stdout,
                    "stderr": result.stderr,
                    "duration_ms": result.duration_ms,
                    "cleanup": result.cleanup,
                }
            )
        )
    else:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        if result.timed_out:
            print(f"teamwork: exec timed out after {timeout}s", file=sys.stderr)
    if result.timed_out:
        return 124
    if result.exit_code == 0:
        return 0
    return max(1, min(result.exit_code, 255))


def add_parsers(sub: argparse._SubParsersAction, common: argparse.ArgumentParser) -> None:
    s = sub.add_parser(
        "sandbox",
        parents=[common],
        help="probe the host sandbox backends and run one command inside the selected jail",
    )
    sub_s = s.add_subparsers(dest="sandbox_command", required=True)

    probe = sub_s.add_parser(
        "probe", parents=[common], help="report the best backend and every alternative"
    )
    probe.add_argument(
        "--backend", default="auto", help="auto, podman, docker, bwrap or apple-container"
    )
    probe.add_argument("--json", dest="as_json", action="store_true")
    probe.set_defaults(func=cmd_sandbox)

    run = sub_s.add_parser(
        "run", parents=[common], help="run one command inside the selected sandbox"
    )
    run.add_argument(
        "--backend", default="auto", help="auto, podman, docker, bwrap or apple-container"
    )
    run.add_argument("--worktree", default="", help="tree to mount at /workspace (default: cwd)")
    run.add_argument("--state", default="", help="lane state to mount at /state (default: sibling)")
    run.add_argument("--image", default="", help=f"OCI image (default: {sandbox.DEFAULT_IMAGE})")
    run.add_argument("--network", default="none", help="none or bridge (default: none)")
    run.add_argument("--memory", default="", help="container memory limit (default: 2g)")
    run.add_argument("--cpus", default="", help="container CPU limit (default: 2)")
    run.add_argument("--pids", type=int, default=0, help="PID limit (default: 512)")
    run.add_argument(
        "--allow-env",
        action="append",
        default=[],
        metavar="NAME",
        help="forward one host variable by name (repeatable; nothing else is forwarded)",
    )
    run.add_argument("--dry-run", action="store_true", help="print the exact argv; run nothing")
    run.add_argument(
        "--json", dest="as_json", action="store_true", help="with --dry-run, print JSON"
    )
    run.add_argument("command", nargs=argparse.REMAINDER, help="command after `--`")
    run.set_defaults(func=cmd_sandbox)

    auth = sub_s.add_parser(
        "auth",
        parents=[common],
        help="log the agent-container image into its provider once, into Runtime/AgentAuth",
    )
    auth.add_argument("--backend", default="auto", help="auto, podman or docker")
    auth.add_argument("--image", default=sandbox.AGENT_IMAGE, help="agent image to log in")
    auth.add_argument("--build", action="store_true", help="build the agent image first")
    auth.add_argument("--dry-run", action="store_true", help="print the login command only")
    auth.set_defaults(func=cmd_sandbox)

    bootstrap = sub_s.add_parser(
        "bootstrap",
        parents=[common],
        help="print or execute the official Podman/Apple container install path",
    )
    bootstrap.add_argument(
        "--backend", default="auto", help="auto, podman, bwrap, docker or apple-container"
    )
    bootstrap.add_argument("--offline", default="", help="local installer path; no network command")
    bootstrap.add_argument("--vm-image", default="", help="local podman machine image path")
    consent = bootstrap.add_mutually_exclusive_group()
    consent.add_argument(
        "--dry-run",
        action="store_true",
        help="print the plan and install nothing (the default)",
    )
    consent.add_argument("--yes", action="store_true", help="execute the printed commands")
    bootstrap.add_argument("--json", dest="as_json", action="store_true")
    bootstrap.set_defaults(func=cmd_sandbox)

    status = sub_s.add_parser("status", parents=[common], help="report the lane's sandbox session")
    status.add_argument("--lane", required=True, metavar="RUN_ID")
    status.add_argument("--json", dest="as_json", action="store_true")
    status.set_defaults(func=cmd_sandbox)

    stop = sub_s.add_parser("stop", parents=[common], help="remove the lane's sandbox session")
    stop.add_argument("--lane", required=True, metavar="RUN_ID")
    stop.add_argument("--json", dest="as_json", action="store_true")
    stop.set_defaults(func=cmd_sandbox)

    run_exec = sub_s.add_parser(
        "exec", parents=[common], help="run one command inside the lane's sandbox session"
    )
    run_exec.add_argument("--lane", required=True, metavar="RUN_ID")
    run_exec.add_argument(
        "--env",
        action="append",
        default=[],
        metavar="NAME=VALUE",
        help="literal exec variable (repeatable; allowlisted before any runtime call)",
    )
    run_exec.add_argument("--timeout", type=int, default=900, metavar="SECONDS")
    run_exec.add_argument("--json", dest="as_json", action="store_true")
    run_exec.add_argument("command", nargs=argparse.REMAINDER, help="command after `--`")
    run_exec.set_defaults(func=cmd_sandbox)
