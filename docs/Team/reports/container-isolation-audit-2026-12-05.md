# Container isolation audit: data plane versus agent plane

Owner: SecurityAuditor. Date: 2026-12-05.

Audit revision: `f786e138` (the clean-study final head).
Related: [Architecture](../Architecture.md).

Audit of the current container plan against the requirement that agents are
isolated from each other and from the host operating system. This report tests
the live plan; it does not change product code.

## 1. Scope and method

The audit covers the rootless Podman path, the Phase 2 session lifecycle, the
Phase 3 `sandbox exec` surface, and the lane integration (`SandboxMode`,
`LaneCommand`, the lane packet hint and the host launcher). It does not audit
the image build, the model proxy, or Phase 4, none of which is enabled.

Evidence:

- The existing live suite at the audit revision:
  `TEAMWORK_LIVE=1 .venv/bin/python -m pytest -q tests/integration/test_sandbox_exec_live.py tests/integration/test_sandbox_session.py`
  returned `3 passed in 46.42s`.
- A two-session isolation probe (`/tmp/opencode/container-audit/probe.py`)
  created two Podman sessions with separate worktrees and state directories and
  ran the checks in section 2. The raw JSON is `/tmp/opencode/container-audit/probe.json`.
- A scratch team `LaneAudit` at `/tmp/opencode/container-lane` set
  `SandboxMode=container` and a fake `LaneCommand` that reports its host
  `pwd`, `HOME`, hostname, PID 1 and environment. The fake command is not an
  agent; it proves where the lane launcher actually runs.
- The code path read: `src/teamwork/lanes.py` (`sandbox_mode`, `build_packet`,
  `_create_lane_sandbox`, `launcher_argv`, `cwd = project_of(root)`),
  `src/teamwork/sandbox.py`, `src/teamwork/lanerun.py` and
  `docs/guide/sandbox.md`.

## 2. What the container data plane actually isolates

Both sessions ran the same hardened plan on rootless Podman 5.7.0 with the
`python:3.12-slim` image. The results:

| Check | Observed |
|---|---|
| Worktree | `pwd` is `/workspace`; the session's own worktree marker is visible |
| Other worktree | the second session's worktree path is not mounted and `cat` fails |
| State | the session's own `/state` marker is visible; the other state path fails |
| Host home | `/home/<user>/.ssh/id_ed25519` and the host project root fail |
| Root filesystem | `/etc/shadow` is permission denied; writes to `/etc` fail read-only; `/root` is permission denied |
| Writable paths | `/workspace`, `/state`, `/tmp` and `/run` only |
| Identity | `uid=1000` and `gid=100` (rootless keep-id), not container root |
| Environment | `HOME=/state/home`, `TMPDIR=/tmp`, `TEAMWORK_SANDBOX=1`; no host `TEAMWORK_*` or `SSH_AUTH_SOCK` |
| Network | no default route; a TCP connection to `1.1.1.1:53` fails |
| Sockets | the Podman socket and `/var/run/docker.sock` are absent |
| PID namespace | PID 1 is `sleep infinity`; the shell is a later PID; `/proc` shows four entries and no host process |
| CPU | `cpu.max` is `200000 100000` (2 CPU quota; `nproc` still reports the host count of 24) |
| Memory | `memory.max` is `2147483648` (2 GiB) |
| PIDs | `pids.max` is `512` |
| Open files | `ulimit -n` is `1024` |
| Cleanup | a 1 s timeout stopped the container in 1.245 s with `cleanup=container-stopped` and status `absent`; a normal stop returned `True` then `False`; no container remained |

Efficiency:

| Measure | Observed |
|---|---:|
| create, session A | 0.152 s |
| create, session B | 0.150 s |
| trivial exec overhead | 234, 264, 274 ms |
| two concurrent 1 s sleeps | 1.311 s wall clock |
| timeout and cleanup | 1.245 s |

The data plane is real, effective for the paths it covers, and fast enough for
tool commands. Two containers cannot see each other's worktree or state, and a
container cannot see the host home, project root, container socket or network.

## 3. What it does not isolate: the agent plane

The lane integration is a command sandbox, not an agent sandbox.

- **The team is not using it.** `SandboxMode` is absent from
  `.pi/Teamwork/Teams/Teamwork/Settings.json`, and the policy default is
  `local` (`src/teamwork/policy.py`). A normal lane therefore starts the agent
  host directly on the host and creates no container.
- **Container mode still runs the host outside.** With
  `SandboxMode=container`, `lane start` writes the three sandbox keys, creates
  the container, adds the packet line, and then starts the host wrapper. The
  packet line is:
  `Sandbox: container teamwork-laneaudit-l-0001. Run every repository command through: teamwork sandbox exec --lane L-0001 -- <command>`.
  That line is advice; nothing enforces it.
- **The host launcher runs at the project root.** `src/teamwork/lanes.py` sets
  `cwd = project_of(root)` before `lanerun.detach`. The scratch lane's fake
  launcher reported `host_pwd=/tmp/opencode/container-lane`,
  `host_home=/home/<user>`, `host_hostname=kpc`,
  `host_proc1=/run/current-system/systemd/lib/systemd/systemd`,
  `host_uid=1000` and `sandbox_env=unset`. It was on the host, not in the
  container. The agent host therefore has the host filesystem, the host home,
  the host PID namespace, the host network and every other lane's worktree and
  team record under `.pi`.
- **The container is stopped on lane exit.** The lane record kept
  `sandbox_backend=podman`, `sandbox_container=teamwork-laneaudit-l-0001` and
  `sandbox_state`; `lane status` reported `exited`; `podman ps -a` was empty.
  Teardown works; isolation of the agent process does not.

The correct statement of the current boundary is: **the agent host is outside
the container; only commands the agent chooses to route through
`teamwork sandbox exec` are isolated.** The agent can read the host and the
other lanes directly, and the packet cannot stop it.

## 4. Usability notes

- `sandbox probe --json` reports Podman rootless 5.7.0 as the best backend and
  Docker unavailable because the rootless Docker socket is not the default
  `/var/run/docker.sock`; a Docker fallback needs
  `DOCKER_HOST=unix:///run/user/<uid>/docker.sock`.
- The `python:3.12-slim` image has no `ps` binary. Process inspection inside the
  container has to use `/proc`, or the operator has to choose a larger image.
- `lane start --prompt ... --print` with an unknown host prints the prompt as
  the argv and bypasses the generated packet, so the sandbox line is absent from
  that dry run. It is a print-only artifact, not the live path.
- The `sandbox` guide is clear about the Phase 3 boundary and the Phase 4
  exclusion. The gap is in the product decision, not in the guide's wording.

## 5. Findings

| ID | Severity | Finding | Owner |
|---|---|---|---|
| H1 | **High** | The team runs lanes with `SandboxMode=local`; no container is created for normal agents, so the current plan does not isolate anything by default. | CEO / Architect |
| H2 | **High** | Even with `SandboxMode=container`, the agent host, model client and host tools run on the host at the project root with the host home and PID namespace. Agents are not isolated from each other or from the host OS; only `sandbox exec` commands are. | Architect (Phase 4 design), Developer (wiring) |
| M1 | Medium | The lane host launcher uses `cwd=project_of(root)`, not the task worktree, so a host agent can read every worktree and the team state. | Developer |
| L1 | Low | The default image lacks `ps`; process inspection needs `/proc` or a larger image. | Architect / Technical Writer |
| L2 | Low | `lane start --prompt --print` with an unknown host prints the prompt as argv and omits the sandbox packet line. | Developer |
| L3 | Info | Docker fallback needs `DOCKER_HOST` for the rootless socket; `probe` reports it unavailable otherwise. | Release Engineer / Technical Writer |

## 6. Verdict

**The container data plane is real, effective, efficient and usable for tool
commands. The agent isolation requirement is not met.** Teamwork does not use
the container by default, and even in container mode the agent host stays
outside, at the project root, with host access. The current Phase 3 plan is a
command sandbox. It cannot truthfully be described as isolating agents from
each other or from the host OS.

To meet the requirement, one of these is needed:

1. **Phase 4:** run the agent CLI and its model proxy inside the per-lane
   container, with the model endpoint reachable through a controlled proxy and
   the worktree as the only writable source. This is the designed path and the
   one the guide already reserves.
2. **A host-level agent sandbox:** wrap the host launcher in bubblewrap,
   Landlock, seccomp and a network namespace with a scrubbed environment and a
   worktree-only filesystem view. This keeps the host agent but still contains
   it; it is a new design, not the current Phase 3.

Until one of these lands, the honest status is: the container isolates the
commands you send it, not the agent that sends them.
