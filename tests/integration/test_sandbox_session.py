"""Integration: the Phase 2 sandbox session contract against real rootless Podman."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from teamwork import sandbox

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts" / "teamwork.py"
LIVE = os.environ.get("TEAMWORK_LIVE") == "1"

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
    team_root = project / ".pi" / "Teamwork" / "Teams" / "TestTeam"
    worktree = team_root / "Runtime" / "Worktrees" / "Tester" / "T-0001"
    worktree.mkdir(parents=True)
    state = sandbox.lane_state_dir(team_root, "L-9999")
    return project, team_root, worktree, state


def _session(
    backend: sandbox.SandboxBackend,
    worktree: Path,
    state: Path,
    image: str,
) -> sandbox.SandboxSession:
    return sandbox.SandboxSession(
        backend=backend.name,
        isolation="container",
        container=sandbox.container_name("TestTeam", "L-9999"),
        lane="L-9999",
        worktree=str(worktree),
        state=str(state),
        image=image,
        network="none",
    )


def _cleanup(backend: sandbox.SandboxBackend, session: sandbox.SandboxSession | None) -> None:
    if session is None:
        return
    try:
        backend.stop(session)
    except (sandbox.SandboxExecError, OSError):
        pass


def _exec(
    backend: sandbox.SandboxBackend,
    session: sandbox.SandboxSession,
    argv: list[str],
    timeout: float = 60.0,
) -> sandbox.ExecResult:
    return backend.exec(session, argv, timeout=timeout)


def _probe(session: sandbox.SandboxSession, fmt: str) -> str:
    done = subprocess.run(
        ["podman", "inspect", "--format", fmt, session.container],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _container_names() -> list[str]:
    done = subprocess.run(
        ["podman", "ps", "-a", "--format", "{{.Names}}"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    return done.stdout.splitlines()


def _cli(args: list[str], env: dict[str, str], timeout: int = 90) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
        check=False,
    )


def test_live_podman_session_mounts_env_identity_limits_and_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    backend = _backend()
    image = _image()
    project, team_root, worktree, state = _paths(tmp_path)
    assert team_root.is_dir()
    name = sandbox.container_name("TestTeam", "L-9999")
    assert name == "teamwork-testteam-l-9999"
    backend.stop(_session(backend, worktree.resolve(), state, image))

    token = uuid.uuid4().hex
    monkeypatch.setenv("TEAMWORK_LIVE_SENTINEL", token)
    (worktree / "worktree-sentinel").write_text(token, encoding="utf-8")
    (project / "project-sentinel").write_text(token, encoding="utf-8")

    session: sandbox.SandboxSession | None = None
    try:
        session = backend.create(
            lane="L-9999",
            worktree=worktree,
            state=state,
            team="TestTeam",
            image=image,
        )
        assert session.container == name
        assert session.backend == "podman"
        assert session.isolation == "container"
        assert session.worktree == str(worktree.resolve())
        assert session.state == str(state)
        assert session.image == image
        assert session.network == "none"
        assert backend.status(session).state == sandbox.SESSION_STATE_RUNNING

        mounts = json.loads(_probe(session, "{{json .Mounts}}"))
        assert len(mounts) == 2, f"observed mounts {mounts!r}"
        assert sorted(
            (mount["Type"], mount["Source"], mount["Destination"], mount["RW"]) for mount in mounts
        ) == [
            ("bind", str(state), "/state", True),
            ("bind", str(worktree.resolve()), "/workspace", True),
        ]
        assert _probe(session, "{{.HostConfig.ReadonlyRootfs}}") == "true"
        assert _probe(session, "{{.HostConfig.NetworkMode}}") == "none"
        assert _probe(session, "{{.HostConfig.PidsLimit}}") == "512"
        assert _probe(session, "{{.HostConfig.Memory}}") == "2147483648"
        assert _probe(session, "{{.HostConfig.NanoCpus}}") == "2000000000"

        host_home = Path.home()
        host_socket = Path("/run/user") / str(os.getuid()) / "podman/podman.sock"
        visibility = _exec(
            backend,
            session,
            [
                "sh",
                "-c",
                "set -u\n"
                "test -f /workspace/worktree-sentinel && echo worktree-sentinel=yes "
                "|| echo worktree-sentinel=no\n"
                "test -e /workspace/project-sentinel && echo project-in-workspace=yes "
                "|| echo project-in-workspace=no\n"
                f"test -e {shlex.quote(str(project))} && echo project-root=yes "
                "|| echo project-root=no\n"
                f"test -e {shlex.quote(str(project / 'project-sentinel'))} "
                "&& echo project-sentinel=yes || echo project-sentinel=no\n"
                f"test -e {shlex.quote(str(host_home))} && echo hosthome=yes "
                "|| echo hosthome=no\n"
                f"test -e {shlex.quote(str(host_home / '.ssh'))} && echo hostssh=yes "
                "|| echo hostssh=no\n"
                f"test -e {shlex.quote(str(host_socket))} && echo podmansock=yes "
                "|| echo podmansock=no\n"
                "test -e /var/run/docker.sock && echo dockersock=yes || echo dockersock=no\n"
                "test -e /root/.ssh && echo rootssh=yes || echo rootssh=no\n"
                "cat /workspace/worktree-sentinel",
            ],
        )
        assert visibility.exit_code == 0, visibility.stderr
        lines = visibility.stdout.splitlines()
        assert lines[-1] == token
        flags = dict(line.split("=", 1) for line in lines[:-1])
        assert flags == {
            "worktree-sentinel": "yes",
            "project-in-workspace": "no",
            "project-root": "no",
            "project-sentinel": "no",
            "hosthome": "no",
            "hostssh": "no",
            "podmansock": "no",
            "dockersock": "no",
            "rootssh": "no",
        }

        env_result = _exec(
            backend,
            session,
            [
                "sh",
                "-c",
                'printf "home=%s\\ntmpdir=%s\\npath=%s\\nmarker=%s\\nsentinel=%s\\n" '
                '"$HOME" "$TMPDIR" "$PATH" "${TEAMWORK_SANDBOX:-absent}" '
                '"${TEAMWORK_LIVE_SENTINEL:-absent}"',
            ],
        )
        assert env_result.exit_code == 0, env_result.stderr
        assert env_result.stdout.splitlines() == [
            "home=/state/home",
            "tmpdir=/tmp",
            "path=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
            "marker=1",
            "sentinel=absent",
        ]

        uid = _exec(backend, session, ["id", "-u"])
        gid = _exec(backend, session, ["id", "-g"])
        assert uid.exit_code == 0, uid.stderr
        assert gid.exit_code == 0, gid.stderr
        assert uid.stdout.strip() == str(os.getuid())
        assert gid.stdout.strip() == str(os.getgid())

        limits = _exec(
            backend,
            session,
            [
                "sh",
                "-c",
                'printf "%s|%s|%s\\n" "$(cat /sys/fs/cgroup/memory.max)" '
                '"$(cat /sys/fs/cgroup/pids.max)" "$(cat /sys/fs/cgroup/cpu.max)"',
            ],
        )
        if limits.exit_code == 0:
            assert limits.stdout.strip() == "2147483648|512|200000 100000", (
                f"cgroup observed {limits.stdout.strip()!r}"
            )
        else:
            assert (
                _probe(session, "{{.HostConfig.Memory}}")
                + "|"
                + _probe(session, "{{.HostConfig.PidsLimit}}")
                + "|"
                + _probe(session, "{{.HostConfig.NanoCpus}}")
                == "2147483648|512|2000000000"
            )

        tmp_write = _exec(
            backend, session, ["sh", "-c", "echo ok > /tmp/live-write && cat /tmp/live-write"]
        )
        assert tmp_write.exit_code == 0, tmp_write.stderr
        assert tmp_write.stdout.strip() == "ok"
        state_write = _exec(backend, session, ["sh", "-c", "echo ok > /state/live-write"])
        assert state_write.exit_code == 0, state_write.stderr
        assert (state / "live-write").read_text(encoding="utf-8") == "ok\n"
        workspace_write = _exec(backend, session, ["sh", "-c", "echo ok > /workspace/live-write"])
        assert workspace_write.exit_code == 0, workspace_write.stderr
        assert (worktree / "live-write").read_text(encoding="utf-8") == "ok\n"
        for target in ("/etc/live-probe", "/live-probe", "/opt/live-probe"):
            denied = _exec(backend, session, ["sh", "-c", f"echo nope > {target}"])
            assert denied.exit_code != 0, f"{target} was writable"
        denied_absent = _exec(
            backend,
            session,
            ["sh", "-c", "test -e /etc/live-probe -o -e /live-probe -o -e /opt/live-probe"],
        )
        assert denied_absent.exit_code != 0

        network = _exec(
            backend,
            session,
            [
                "python",
                "-c",
                "import socket; socket.setdefaulttimeout(2); "
                "socket.create_connection(('1.1.1.1', 53), 2)",
            ],
            timeout=20,
        )
        assert network.exit_code != 0, network.stdout

        exit_42 = _exec(backend, session, ["sh", "-c", "exit 42"])
        assert exit_42.exit_code == 42
        assert exit_42.timed_out is False
        timed = _exec(backend, session, ["sleep", "9"], timeout=0.5)
        assert timed.timed_out is True
        assert timed.exit_code == -1
        assert timed.cleanup == sandbox.EXEC_CLEANUP_STOPPED
        assert backend.status(session).state == sandbox.SESSION_STATE_ABSENT
        assert session.container not in _container_names()
        assert backend.stop(session) is False

        session = backend.create(
            lane="L-9999",
            worktree=worktree,
            state=state,
            team="TestTeam",
            image=image,
        )
        assert backend.stop(session) is True
        assert backend.stop(session) is False
        assert backend.status(session).state == sandbox.SESSION_STATE_ABSENT
        assert session.container not in _container_names()
        with pytest.raises(sandbox.SandboxExecError):
            backend.exec(session, ["true"])
    finally:
        _cleanup(backend, session)


def test_live_podman_cli_status_stop_and_unknown_lane(tmp_path: Path) -> None:
    backend = _backend()
    image = _image()
    project, team_root, worktree, state = _paths(tmp_path)
    name = sandbox.container_name("TestTeam", "L-9999")
    backend.stop(_session(backend, worktree.resolve(), state, image))

    lanes = team_root / "Runtime" / "Lanes"
    lanes.mkdir(parents=True, exist_ok=True)
    record = {
        "id": "L-9999",
        "state": "running",
        "sandbox_backend": "podman",
        "sandbox_container": name,
        "sandbox_state": str(state),
    }
    (lanes / "L-9999.json").write_text(json.dumps(record) + "\n", encoding="utf-8")
    env = {
        key: value
        for key, value in os.environ.items()
        if key not in ("TEAMWORK_ROOT", "TEAMWORK_TEAM")
    }

    session: sandbox.SandboxSession | None = None
    try:
        session = backend.create(
            lane="L-9999",
            worktree=worktree,
            state=state,
            team="TestTeam",
            image=image,
        )
        status = _cli(
            [
                "--project",
                str(project),
                "--team",
                "TestTeam",
                "sandbox",
                "status",
                "--lane",
                "L-9999",
                "--json",
            ],
            env,
        )
        assert status.returncode == 0, status.stderr
        assert json.loads(status.stdout) == {
            "ok": True,
            "lane": "L-9999",
            "backend": "podman",
            "container": name,
            "state": "running",
            "exit_code": None,
            "state_dir": str(state),
        }

        unknown = _cli(
            [
                "--project",
                str(project),
                "--team",
                "TestTeam",
                "sandbox",
                "status",
                "--lane",
                "L-0000",
                "--json",
            ],
            env,
        )
        assert unknown.returncode == 2
        assert json.loads(unknown.stdout) == {
            "ok": False,
            "lane": "L-0000",
            "error": "unknown lane L-0000",
        }

        stopped = _cli(
            [
                "--project",
                str(project),
                "--team",
                "TestTeam",
                "sandbox",
                "stop",
                "--lane",
                "L-9999",
                "--json",
            ],
            env,
        )
        assert stopped.returncode == 0, stopped.stderr
        assert json.loads(stopped.stdout) == {
            "ok": True,
            "lane": "L-9999",
            "container": name,
            "stopped": True,
        }
        assert backend.status(session).state == sandbox.SESSION_STATE_ABSENT
        assert name not in _container_names()

        again = _cli(
            [
                "--project",
                str(project),
                "--team",
                "TestTeam",
                "sandbox",
                "stop",
                "--lane",
                "L-9999",
                "--json",
            ],
            env,
        )
        assert again.returncode == 0, again.stderr
        assert json.loads(again.stdout) == {
            "ok": True,
            "lane": "L-9999",
            "container": name,
            "stopped": False,
        }
    finally:
        _cleanup(backend, session)


def test_live_podman_parallel_containers_are_isolated_from_each_other_and_host(
    tmp_path: Path,
) -> None:
    backend = _backend()
    image = _image()
    project = tmp_path / "project"
    team_root = project / ".pi" / "Teamwork" / "Teams" / "ParallelTeam"
    wt_a = team_root / "Runtime" / "Worktrees" / "Developer-1" / "T-0001"
    wt_b = team_root / "Runtime" / "Worktrees" / "Developer-2" / "T-0002"
    wt_a.mkdir(parents=True)
    wt_b.mkdir(parents=True)
    state_a = sandbox.lane_state_dir(team_root, "L-9991")
    state_b = sandbox.lane_state_dir(team_root, "L-9992")
    (wt_a / "lane-a.txt").write_text("secret-a\n", encoding="utf-8")
    (wt_b / "lane-b.txt").write_text("secret-b\n", encoding="utf-8")
    (project / "host-secret.txt").write_text("host-only\n", encoding="utf-8")

    session_a: sandbox.SandboxSession | None = None
    session_b: sandbox.SandboxSession | None = None
    try:
        session_a = backend.create(
            lane="L-9991", worktree=wt_a, state=state_a, team="ParallelTeam", image=image
        )
        session_b = backend.create(
            lane="L-9992", worktree=wt_b, state=state_b, team="ParallelTeam", image=image
        )
        assert session_a.container != session_b.container
        assert backend.status(session_a).state == sandbox.SESSION_STATE_RUNNING
        assert backend.status(session_b).state == sandbox.SESSION_STATE_RUNNING

        write_tmp_a = _exec(
            backend,
            session_a,
            ["sh", "-c", "echo only-in-a > /tmp/lane-marker && echo only-in-a > /state/home/a"],
        )
        assert write_tmp_a.exit_code == 0, write_tmp_a.stderr

        check_b = _exec(
            backend,
            session_b,
            [
                "sh",
                "-c",
                "test -f /workspace/lane-b.txt && echo own-ws=yes || echo own-ws=no\n"
                "test -e /workspace/lane-a.txt && echo other-ws=yes || echo other-ws=no\n"
                "test -e /tmp/lane-marker && echo other-tmp=yes || echo other-tmp=no\n"
                "test -e /state/home/a && echo other-state=yes || echo other-state=no\n"
                f"test -e {shlex.quote(str(project / 'host-secret.txt'))} "
                "&& echo host-secret=yes || echo host-secret=no\n"
                f"test -e {shlex.quote(str(wt_a / 'lane-a.txt'))} "
                "&& echo host-other-wt=yes || echo host-other-wt=no\n"
                "ls /proc | grep -E '^[0-9]+$' | wc -l",
            ],
        )
        assert check_b.exit_code == 0, check_b.stderr
        lines = check_b.stdout.splitlines()
        flags = dict(line.split("=", 1) for line in lines[:-1])
        assert flags == {
            "own-ws": "yes",
            "other-ws": "no",
            "other-tmp": "no",
            "other-state": "no",
            "host-secret": "no",
            "host-other-wt": "no",
        }
        assert int(lines[-1].strip()) < 15

        assert backend.stop(session_a) is True
        session_a = None
        assert backend.status(session_b).state == sandbox.SESSION_STATE_RUNNING
        still_ok = _exec(backend, session_b, ["cat", "/workspace/lane-b.txt"])
        assert still_ok.exit_code == 0
        assert still_ok.stdout.strip() == "secret-b"
        assert backend.stop(session_b) is True
        session_b = None
    finally:
        _cleanup(backend, session_a)
        _cleanup(backend, session_b)
