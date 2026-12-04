# Phase 2 sandbox security audit

Owner: SecurityAuditor. Date: 2026-12-04.
Related: [this report](#phase-2-sandbox-security-audit).

**Task:** T-0001 (AC-SB2-5), source P-0018, contract `Architecture.md` 24.8,
ADR `D-20261204-Architect`
**Auditor:** SecurityAuditor, independent of the T-0075 implementation and the
T-0008 Tester record
**Revision audited:** `9b1b556e22b2cf4fca5a6dcb4f93eb130456cb23` (branch base)
**Test record:** TS-0077 `security/sandbox`, owner SecurityAuditor, re-issued by
this audit (see "TS-0077 disposition")

## 1. Scope

This is an audit of the Phase 2 sandbox as a **security boundary**, not as a
feature. It covers:

- `src/teamwork/sandbox.py`: Phase 2 create/exec/status/stop, the OCI argv, the
  session path checks, the state directory and the container name.
- `src/teamwork/lanes.py`: creation, fail-closed handling, and teardown on
  stop, finish, reap, preempt and timeout.
- `src/teamwork/commands/sandboxcmd.py`: CLI status/stop error objects and the
  one-shot `sandbox run` plan.
- The frozen contract in `docs/Team/Architecture.md` 24.8, the implementation
  tests in `tests/unit/test_sandbox.py`, and the integration tests in
  `tests/integration/test_sandbox_session.py` and
  `tests/integration/test_sandbox_flow.py`.
- The peer context in `docs/Team/reports/agent-isolation-2026-12-04.md`.

Out of scope: Phase 3 `exec` of tool commands, the Phase 4 agent CLI, live
Docker on this host (its rootless socket is not the default here), and any
claim that a container is a kernel boundary.

## 2. Threat model

Assets behind the boundary: the operator's HOME, SSH keys, cloud and API
credentials, the project root, `.pi`, the podman/docker control socket, other
lanes' worktrees and state, the host kernel, and the integrity of the branch
contents mounted at `/workspace`.

Adversary: code running inside the lane container. In Phase 2 that is only
`sleep infinity`, but the image, entrypoint and any future `exec` payload are
attacker-reachable surfaces. Phase 3 will run task code there; a compromised
dependency is the realistic vector.

Boundary: Linux namespaces, cgroups v2, a rootless user namespace and a
read-only root filesystem. Containers **share the host kernel**. They are a
namespace and cgroup boundary, **not a kernel boundary**. A kernel or runtime
escape defeats every control below. Hostile multi-tenant code needs a microVM
(Kata Containers, gVisor or Firecracker); the container tier is appropriate
only for trusted-ish single-operator code with a reduced blast radius.

The controls evaluated: exactly two mounts, read-only root plus `/tmp` and
`/run` tmpfs, `--cap-drop=ALL`, `no-new-privileges`, userns keep-id (Podman) or
an explicit UID (Docker), CPU/memory/PID/nofile limits, `--network=none`, a
deterministic collision-safe name, a 0700 state directory, resolved path
validation, an allowlist-only environment, fail-closed create, teardown on
every terminal path, and error messages that do not echo secrets.

## 3. Static review

| Control | Code | Verdict |
|---|---|---|
| Exactly two mounts | `_OciBackend._create_argv` adds only `worktree -> /workspace` and `state -> /state`; no project root, `.pi`, HOME, SSH, socket or runtime dir | pass |
| Mount path validation | `_session_paths` resolves both paths, requires the state to be exactly `Runtime/Lanes/<lane>/state` and the worktree to sit under `Runtime/Worktrees`; rejects everything else | pass |
| Read-only root | `--read-only --tmpfs /tmp --tmpfs /run` | pass |
| Capabilities | `--cap-drop=ALL` on Podman, Docker and the session path | pass (live CapEff 0) |
| Privilege escalation | `--security-opt=no-new-privileges` on both OCI backends | pass |
| Identity | Podman `--userns=keep-id`; Docker `--user <uid>:<gid>`; no container root | pass |
| Limits | `--cpus`, `--memory`, `--pids-limit`, `--ulimit nofile=1024:1024` | pass (nofile static) |
| Network | `create` raises unless `network == "none"`; argv uses `--network=none` | pass |
| Container name | `container_name` slugs team and lane, caps at 63 chars, validates `[a-z0-9-]`; a duplicate name makes create fail rather than reuse | pass |
| State directory | `lane_state_dir` rejects `.`, `..` and separators, creates `Runtime/Lanes/<lane>/state` and `chmod 0700` | pass |
| Environment | `_session_env` builds an allowlist-only env (`HOME`, `TMPDIR`, `PATH`, `TEAMWORK_SANDBOX`) plus named `env_allowlist` entries read from the host; host env is never copied wholesale | pass |
| Fail-closed create | `_create_lane_sandbox` writes backend/container/state before create; `SandboxCreateError` stops the provisional container, marks the lane failed, releases the slot and appends a ledger event | pass |
| Teardown | `_stop_lane_sandbox` on stop, preempt, reap and finish; `refresh` kills a timed-out or silent lane and the finish path stops its sandbox; `stop` inspects then `rm -f`, tolerating an already-absent container | pass |
| Error messages | create/exec/stop errors carry the runtime, container name, exit code and stderr; env values are not interpolated; ledger errors are one line capped at 200 chars | pass (no secret observed) |
| CLI status/stop | missing lane and missing session return `{"ok": false, "lane": ..., "error": ...}` and exit 2; status reports backend, container, state, exit code and state dir | pass |
| Image trust | `DEFAULT_IMAGE = docker.io/library/python:3.12-slim` by **tag**, no digest | **finding F-1** |

Two observations that are not Phase 2 defects: the legacy `SandboxLauncher`
local mode still uses the denylist `scrub_env`, but local mode is explicitly
not an isolation boundary; and `exec(env=...)` forwards caller-supplied pairs
without an allowlist, which must be gated before Phase 3 uses it.

## 4. Live probes

Host: Linux, rootless Podman 5.7.0 (`podman info` reports rootless true), image
`docker.io/library/python:3.12-slim` already present, branch base
`9b1b556e22b2cf4fca5a6dcb4f93eb130456cb23`.

### 4.1 Peer tests reproduced independently

```text
$ TEAMWORK_LIVE=1 .venv/bin/python -m pytest -q \
    tests/integration/test_sandbox_session.py tests/integration/test_sandbox_flow.py
......                                                                   [100%]
6 passed in 26.35s
```

Without `TEAMWORK_LIVE=1` the four live tests skip and two pass. The peer
record was not trusted for this result; the command was run here at the
revision above.

### 4.2 Own create/inspect/exec/stop probe

The probe imported `teamwork.sandbox`, built a temporary team tree at
`/tmp/opencode/sbprobe` with `Runtime/Worktrees/SecurityAuditor/L-9001` and
`Runtime/Lanes/L-9001/state`, then called:

```python
b = sandbox.backend_for("auto")
s = b.create(
    lane="L-9001", worktree=wt, state=sandbox.lane_state_dir(root, "L-9001"), team="Teamwork"
)
```

Observed: `backend=podman`, rootless `true`, version `5.7.0`,
`state_mode=0o700`, session container `teamwork-teamwork-l-9001`.

`podman inspect` on the running container:

```json
{"ro":true,
 "capdrop":["CAP_CHOWN","CAP_DAC_OVERRIDE","CAP_FOWNER","CAP_FSETID","CAP_KILL",
            "CAP_NET_BIND_SERVICE","CAP_SETFCAP","CAP_SETGID","CAP_SETPCAP",
            "CAP_SETUID","CAP_SYS_CHROOT"],
 "secopt":["no-new-privileges"],
 "userns":"private",
 "mem":2147483648,
 "pids":512,
 "nano":2000000000,
 "net":"none",
 "mounts":[
   {"Type":"bind","Source":"/tmp/opencode/sbprobe/Runtime/Worktrees/SecurityAuditor/L-9001","Destination":"/workspace","RW":true},
   {"Type":"bind","Source":"/tmp/opencode/sbprobe/Runtime/Lanes/L-9001/state","Destination":"/state","RW":true}],
 "env":["container=podman","no_proxy=127.0.0.1,localhost,::1","NO_PROXY=127.0.0.1,localhost,::1",
        "PYTHON_VERSION=3.12.16","PYTHON_SHA256=...","LANG=C.UTF-8","TMPDIR=/tmp",
        "HOME=/state/home","PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "GPG_KEY=...","TEAMWORK_SANDBOX=1","HOSTNAME=..."],
 "user":"1000:100",
 "image":"docker.io/library/python:3.12-slim"}
```

The `env` entries are image defaults plus the four allowlisted values; no host
`TEAMWORK_*`, cloud, SSH, GPG private, token or socket variable crossed. The
exact mount count is two. Inside the container:

```text
$ podman exec <ctr> id
uid=1000(pingz) gid=100(users) groups=100(users)

$ podman exec <ctr> grep Cap /proc/self/status
CapInh: 0000000000000000
CapPrm: 0000000000000000
CapEff: 0000000000000000
CapBnd: 0000000000000000
CapAmb: 0000000000000000

$ podman exec <ctr> sh -c 'cat /proc/net/dev | tail -n +3 | wc -l'
1
$ podman exec <ctr> sh -c 'mount | head'
overlay on / type overlay (ro,relatime,...)
/dev/nvme0n1p2 on /workspace type ext4 (rw,relatime)
/dev/nvme0n1p2 on /state type ext4 (rw,relatime)
tmpfs on /etc/hosts ...
```

`CapDrop` in Inspect lists the default capability set, but the effective,
permitted, inheritable and bounding sets are all zero: the capability drop is
real, not cosmetic. The root filesystem is a read-only overlay; only the two
intended bind mounts are writable; the network namespace has no interface
beyond loopback.

Teardown:

```text
stop True
after absent
podman container exists <ctr> -> exit 1 (does not exist)
```

No container, mount or state directory was left behind; `/state` was mode
0700 and owned by uid 1000.

### 4.3 Docker

The Docker backend is unit-tested and its argv carries `--init`,
`--security-opt=no-new-privileges`, `--cap-drop=ALL` and an explicit
`--user <uid>:<gid>`, but Docker is **not** the live host's default and its
rootless socket was not probed. No live Docker claim is made here.

## 5. Findings

| ID | Severity | Finding | Owner |
|---|---|---|---|
| F-1 | **Medium** | The image is referenced by mutable tag `docker.io/library/python:3.12-slim`, not by digest. A tag move or registry compromise changes what runs inside the boundary; the container has RW `/workspace`, so a malicious image or entrypoint can tamper with the branch the host later reads and runs. | Developer / operator |
| F-2 | Low | `/tmp` and `/run` tmpfs have no `size=` cap. A process can fill them up to the 2 GiB memory cgroup, causing container OOM but not host memory exhaustion. | Developer |
| F-3 | Low | Detached session containers omit `--rm`. Normal stop/reap/finish remove them (`rm -f`), but a host crash leaves `sleep infinity` containers; the deterministic name then makes the next create fail closed with a name collision. Recovery is `teamwork lane stop/reap`. Availability, not confidentiality. | Developer |
| F-4 | Low | `SandboxSession.exec(env=...)` forwards caller pairs without scrub or allowlist. Phase 2 callers pass none; Phase 3 must gate this before tool commands run. | Developer (Phase 3) |
| F-5 | Low | A timed-out `podman exec` kills the local client and returns `timed_out`, but the in-container process may survive until the container is stopped. Phase 2 only execs health checks. | Developer (Phase 3) |
| F-6 | Info | Docker is unit-tested but not live-probed on this host; its rootless socket is not the default. The report does not claim a live Docker result. | Tester / operator |

No high-severity finding is open. F-1 is a supply-chain residual risk owned by
the Developer and the operator; it does not block the Phase 2 lifecycle, which
runs no task code and has no network.

## 6. Residual risks

- **Shared kernel.** A kernel or runtime escape is outside every control in
  this report. Hostile multi-tenant code requires a microVM (Kata, gVisor or
  Firecracker); the container tier is a namespace/cgroup boundary only.
- **Image supply chain.** The tag is not a digest (F-1); pulling and verifying
  an image is an operator responsibility.
- **RW worktree and state.** A compromised container can alter the branch
  contents and its own state by design; integrity depends on review and on the
  image being trustworthy.
- **Rootless Podman is not a tenant boundary against the host user.** The
  container runs as the operator's uid; it protects the host from accidental
  and semi-hostile code, not from a kernel exploit or a hostile co-tenant.
- **Resource limits bound, but do not eliminate, CPU and memory contention.**
- **Phase 3 widens the surface.** `exec` of arbitrary tool commands, env
  pass-through (F-4) and exec timeouts (F-5) need their own review before that
  phase is trusted.

## 7. TS-0077 disposition

TS-0077 was recorded under SecurityAuditor by the Architect and run with
`--force` to clear a pre-existing coverage gap for the docs-only T-0005
contract. **TS-0077 is not credited.** Its forced pass at `573db6bb` is not
evidence for this boundary and is not relied on anywhere in this report.

The record was removed and re-issued to SecurityAuditor with the independent
command above; the new TS-0077 run is the real security/sandbox layer. This
audit, its live probe and that record supersede the forced entry.

## 8. Verdict

**Pass for the Phase 2 lifecycle boundary at `9b1b556e`.** The two-mount
contract holds, the root is read-only, capabilities are empty, no-new-privileges
is set, the userns keep-id identity is correct, limits and `--network=none`
are applied, host environment does not cross, create fails closed, and stop
leaves no container behind. One medium supply-chain finding (mutable image tag)
and four low findings are recorded for their owners; none is a Phase 2 merge
blocker. Containers are not a kernel boundary, and hostile code still requires
a microVM.
