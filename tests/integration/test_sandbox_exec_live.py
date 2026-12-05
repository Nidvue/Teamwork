"""Integration: Phase 3 sandbox exec against real rootless Podman."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from teamwork import sandbox

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"
LIVE = os.environ.get("TEAMWORK_LIVE") == "1"
LANE = "L-9999"
TEAM = "TestTeam"
NAME = "teamwork-testteam-l-9999"
JSON_KEYS = {
    "ok",
    "lane",
    "exit_code",
    "timed_out",
    "stdout",
    "stderr",
    "duration_ms",
    "cleanup",
}

pytestmark = [
    pytest.mark.skipif(not LIVE, reason="live sandbox proof; set TEAMWORK_LIVE=1"),
    pytest.mark.skipif(shutil.which("podman") is None, reason="podman is not installed"),
    pytest.mark.skipif(os.name == "nt", reason="the live proof assumes a POSIX uid"),
]


def _backend() -> sandbox.SandboxBackend:
    try:
        backend = sandbox.backend_for("auto")
    except sandbox.SandboxUnavailable as exc:
        pytest.skip(f"no Phase 2 sandbox backend is ready: {exc}")
    if backend.name != "podman":
        pytest.skip(f"podman is not the selected backend; auto chose {backend.name}")
    return backend


def _image() -> str:
    image = os.environ.get("TEAMWORK_LIVE_IMAGE", sandbox.DEFAULT_IMAGE)
    done = subprocess.run(
        ["podman", "image", "exists", image],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if done.returncode != 0:
        pytest.skip(f"image {image} is not present; pull it before the live proof")
    return image


def _paths(tmp_path: Path) -> tuple[Path, Path, Path, Path]:
    project = tmp_path / "project"
    team_root = project / ".pi" / "Teamwork" / "Teams" / TEAM
    worktree = team_root / "Runtime" / "Worktrees" / "Tester" / "T-0001"
    worktree.mkdir(parents=True)
    state = sandbox.lane_state_dir(team_root, LANE)
    return project, team_root, worktree, state


def _record(team_root: Path, state: Path) -> None:
    lanes = team_root / "Runtime" / "Lanes"
    lanes.mkdir(parents=True, exist_ok=True)
    record = {
        "id": LANE,
        "state": "running",
        "sandbox_backend": "podman",
        "sandbox_container": NAME,
        "sandbox_state": str(state),
    }
    (lanes / f"{LANE}.json").write_text(json.dumps(record) + "\n", encoding="utf-8")


def _host_env(**extra: str) -> dict[str, str]:
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("TEAMWORK_ROOT", "TEAMWORK_TEAM", "TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST")
    }
    env.update(extra)
    return env


def _cli(args: list[str], env: dict[str, str], timeout: int = 120) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


def _names() -> list[str]:
    done = subprocess.run(
        ["podman", "ps", "-a", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def _sleep_args() -> list[str]:
    done = subprocess.run(
        ["ps", "-eo", "args"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return [line for line in done.stdout.splitlines() if "sleep 300" in line]


def _cleanup(backend: sandbox.SandboxBackend, session: sandbox.SandboxSession | None) -> None:
    if session is None:
        return
    try:
        backend.stop(session)
    except (sandbox.SandboxExecError, OSError):
        pass


def _json(done: subprocess.CompletedProcess) -> dict:
    return json.loads(done.stdout)


def _base(project: Path) -> list[str]:
    return ["--project", str(project), "--team", TEAM, "sandbox"]


def _exec(base: list[str], env: dict[str, str], *command: str, timeout: int = 900) -> list[str]:
    return [
        *base,
        "exec",
        "--lane",
        LANE,
        "--timeout",
        str(timeout),
        "--json",
        "--",
        *command,
    ]


def test_live_exec_environment_timeout_cleanup_and_lock(tmp_path: Path) -> None:
    backend = _backend()
    image = _image()
    project, team_root, worktree, state = _paths(tmp_path)
    assert sandbox.container_name(TEAM, LANE) == NAME
    _record(team_root, state)
    token = uuid.uuid4().hex
    env = _host_env(
        TEAMWORK_LIVE_SENTINEL=token,
        TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST="SAFE",
    )
    base = _base(project)
    lock_path = sandbox.exec_lock_path(team_root, LANE)
    session: sandbox.SandboxSession | None = None
    try:
        session = backend.create(
            lane=LANE,
            worktree=worktree,
            state=state,
            team=TEAM,
            image=image,
        )

        status = _cli([*base, "status", "--lane", LANE, "--json"], env)
        assert status.returncode == 0, status.stderr
        assert _json(status) == {
            "ok": True,
            "lane": LANE,
            "backend": "podman",
            "container": NAME,
            "state": "running",
            "exit_code": None,
            "state_dir": str(state),
        }
        status_text = _cli([*base, "status", "--lane", LANE], env)
        assert status_text.returncode == 0
        assert status_text.stdout.strip() == f"{LANE} podman {NAME} running"

        script = (
            'printf "sentinel=%s\\nsafe=%s\\npwd=%s\\nhome=%s\\n" '
            '"${TEAMWORK_LIVE_SENTINEL:-absent}" "$SAFE" "$PWD" "$HOME"\n'
            "echo workspace > /workspace/exec-write\n"
            "echo state > /state/exec-write\n"
        )
        run = _cli(
            [
                *base,
                "exec",
                "--lane",
                LANE,
                "--env",
                "SAFE=value",
                "--json",
                "--",
                "sh",
                "-c",
                script,
            ],
            env,
        )
        assert run.returncode == 0, run.stderr
        payload = _json(run)
        assert set(payload) == JSON_KEYS
        assert payload["ok"] is True
        assert payload["lane"] == LANE
        assert payload["exit_code"] == 0
        assert payload["timed_out"] is False
        assert payload["cleanup"] == "none"
        assert "sentinel=absent" in payload["stdout"]
        assert "safe=value" in payload["stdout"]
        assert "pwd=/workspace" in payload["stdout"]
        assert "home=/state/home" in payload["stdout"]
        assert (worktree / "exec-write").read_text(encoding="utf-8") == "workspace\n"
        assert (state / "exec-write").read_text(encoding="utf-8") == "state\n"

        network = _cli(
            _exec(
                base,
                env,
                "python",
                "-c",
                "import socket; socket.setdefaulttimeout(2); "
                "socket.create_connection(('1.1.1.1', 53), 2)",
            ),
            env,
        )
        network_payload = _json(network)
        assert network.returncode != 0
        assert network_payload["ok"] is False
        assert network_payload["exit_code"] != 0
        assert network_payload["timed_out"] is False
        assert network_payload["cleanup"] == "none"

        home_marker = worktree / "home-marker"
        denied = _cli(
            [
                *base,
                "exec",
                "--lane",
                LANE,
                "--env",
                "HOME=/tmp",
                "--json",
                "--",
                "touch",
                "/workspace/home-marker",
            ],
            _host_env(
                TEAMWORK_LIVE_SENTINEL=token,
                TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST="SAFE,HOME",
            ),
        )
        assert denied.returncode == 2
        assert _json(denied) == {
            "ok": False,
            "lane": LANE,
            "error": (
                "exec environment variable 'HOME' is not allowed: "
                "the name is reserved by the sandbox"
            ),
        }
        assert not home_marker.exists()

        unlisted_marker = worktree / "unlisted-marker"
        unlisted = _cli(
            [
                *base,
                "exec",
                "--lane",
                LANE,
                "--env",
                "UNSAFE=x",
                "--json",
                "--",
                "touch",
                "/workspace/unlisted-marker",
            ],
            env,
        )
        assert unlisted.returncode == 2
        assert _json(unlisted) == {
            "ok": False,
            "lane": LANE,
            "error": (
                "exec environment variable 'UNSAFE' is not allowed: "
                "the name is not in the exec environment allowlist"
            ),
        }
        assert not unlisted_marker.exists()

        bad_timeout = _cli(
            [*base, "exec", "--lane", LANE, "--timeout", "0", "--json", "--", "true"],
            env,
        )
        assert bad_timeout.returncode == 2
        assert _json(bad_timeout) == {
            "ok": False,
            "lane": LANE,
            "error": "timeout must be an integer from 1 to 3600 seconds",
        }

        rm_lock = _cli(_exec(base, env, "rm", "-f", "/state/.exec.lock"), env)
        assert rm_lock.returncode == 0, rm_lock.stderr
        assert _json(rm_lock)["ok"] is True
        assert lock_path.is_file()
        assert not (state / ".exec.lock").exists()

        with sandbox.exec_lock(team_root, LANE):
            started = time.monotonic()
            blocked = _cli(_exec(base, env, "true"), env)
            elapsed = time.monotonic() - started
        assert blocked.returncode == 2
        assert _json(blocked) == {
            "ok": False,
            "lane": LANE,
            "error": "another exec is running",
        }
        assert elapsed >= 4.0
        released = _cli(_exec(base, env, "sh", "-c", "echo released"), env)
        assert released.returncode == 0, released.stderr
        assert _json(released)["stdout"].strip() == "released"

        baseline = _sleep_args()
        before_names = set(_names())
        started = time.monotonic()
        timed = _cli(_exec(base, env, "sleep", "300", timeout=1), env)
        elapsed = time.monotonic() - started
        assert timed.returncode == 124, timed.stderr
        timed_payload = _json(timed)
        assert set(timed_payload) == JSON_KEYS
        assert timed_payload["ok"] is False
        assert timed_payload["lane"] == LANE
        assert timed_payload["exit_code"] == -1
        assert timed_payload["timed_out"] is True
        assert timed_payload["cleanup"] == "container-stopped"
        assert elapsed < 5.0, f"timeout cleanup took {elapsed:.2f}s"
        assert NAME not in _names()
        assert before_names - set(_names()) == {NAME}
        assert _sleep_args() == baseline

        absent = _cli([*base, "status", "--lane", LANE, "--json"], env)
        assert absent.returncode == 0
        assert _json(absent) == {
            "ok": True,
            "lane": LANE,
            "backend": "podman",
            "container": NAME,
            "state": "absent",
            "exit_code": None,
            "state_dir": str(state),
        }
        absent_text = _cli([*base, "status", "--lane", LANE], env)
        assert absent_text.stdout.strip() == f"{LANE} podman {NAME} absent"

        stop_absent = _cli([*base, "stop", "--lane", LANE, "--json"], env)
        assert stop_absent.returncode == 0
        assert _json(stop_absent) == {
            "ok": True,
            "lane": LANE,
            "container": NAME,
            "stopped": False,
        }
        stop_absent_text = _cli([*base, "stop", "--lane", LANE], env)
        assert stop_absent_text.stdout.strip() == f"{LANE} {NAME} absent"

        session = backend.create(
            lane=LANE,
            worktree=worktree,
            state=state,
            team=TEAM,
            image=image,
        )
        assert _cli([*base, "status", "--lane", LANE], env).stdout.strip() == (
            f"{LANE} podman {NAME} running"
        )
        removed = _cli([*base, "stop", "--lane", LANE, "--json"], env)
        assert removed.returncode == 0
        assert _json(removed) == {
            "ok": True,
            "lane": LANE,
            "container": NAME,
            "stopped": True,
        }
        removed_text = _cli([*base, "stop", "--lane", LANE], env)
        assert removed_text.stdout.strip() == f"{LANE} {NAME} absent"
        assert NAME not in _names()
    finally:
        _cleanup(backend, session)
