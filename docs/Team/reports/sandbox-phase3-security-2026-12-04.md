# Phase 3 sandbox exec security delta

Owner: SecurityAuditor. Date: 2026-12-04.
Related: [this report](#phase-3-sandbox-exec-security-delta).

**Task:** T-0002 (delta audit of Phase 3 exec), contract `Architecture.md` 24.9,
Phase 3 landed at `a93be4e4`.
**Revision audited:** `22f1b5c4f966e53c0583bf1fb52ff5f60c38bc6d` (branch base).
**Test record:** new `security/sandbox-exec` record created by this audit.
TS-0077 remains the Phase 2 `security/sandbox` record and is not this delta.

## 1. Scope

The Phase 3 delta adds one host-to-container command path:
`teamwork sandbox exec --lane <run-id> [--env NAME=VALUE] [--timeout N] [--json] -- <command>`.
This audit covers that surface, not a feature: the exec environment allowlist,
the host-only lock, the timeout force-stop and its no-leftover invariant, the
CLI exit/JSON contract, the lane packet hint, and the unchanged local/readonly
and Phase 4 boundaries. It re-verifies the Phase 2 mount, capability, userns and
network controls that the exec path inherits.

Out of scope: the Phase 4 agent CLI and model proxy, a kernel boundary claim,
and live Docker (not the default backend on this host).

## 2. Threat model

The container now runs arbitrary repository commands, not only `sleep
infinity`. A command is attacker-reachable through a compromised dependency,
a malicious task instruction or a hostile test. Assets outside the boundary:
the host environment and credentials, HOME, SSH keys, the project root, `.pi`,
other lanes, the Podman socket, and the host kernel. Inside the boundary:
`/workspace` and `/state` are writable by design; the root filesystem is
read-only and there is no network.

Containers share the host kernel. The boundary is namespaces, cgroups and a
rootless user namespace; it is **not a kernel boundary**. Hostile multi-tenant
code needs a microVM (Kata, gVisor or Firecracker). The controls below reduce
blast radius for trusted-ish single-operator code; a kernel or runtime escape
defeats all of them.

## 3. Static review

| Control | Code | Verdict |
|---|---|---|
| Fixed exec allowlist | `EXEC_ENV_ALLOWLIST` = `CI`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TZ`, `NO_COLOR`, `PYTHONHASHSEED`, `PYTHONUNBUFFERED`, `PYTHONDONTWRITEBYTECODE` | pass |
| Project allowlist | `Settings.json` -> `SandboxExecEnvAllowlist`, plus `TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST`; union with the fixed tuple | pass |
| Denial wins over union | `_exec_env_denial` runs before the allowlist membership check; reserved names, `TEAMWORK_*`, sensitive prefixes and substrings, and `TEAMWORK_EXEC_TOKEN` always fail | pass |
| Literal only | `_parse_exec_env` splits on the first `=`; no expansion, no host lookup, no shell join; `validate_exec_env` returns the literal mapping | pass |
| No host inheritance | CLI passes only `--env` pairs; `backend.exec` validates again; create-time `_session_env` is a separate path and is never reused as an exec allowlist | pass |
| Pre-runtime validation | CLI validates before the lock and before `_lane_session`; backend validates before `status` and before the runtime call; direct API without `allowlist` validates against the fixed tuple only | pass |
| Host-only lock | `exec_lock_path` is `<team>/Runtime/Lanes/<lane>/.exec.lock`, the parent of `lane_state_dir`, outside both mounts; `fcntl.flock` with `LOCK_EX|LOCK_NB`, 5 s wait then `SandboxExecLocked`; `finally` unlocks and closes; no unlink | pass |
| Lock scope | CLI takes the lock before reading the lane record and holds it through `backend.exec` | pass |
| In-container unlink | `/state` is the only mounted part of the lane directory; `rm -f /state/.exec.lock` inside cannot reach the host lock | pass (live) |
| Timeout cleanup | On `TimeoutExpired` the backend calls `_cleanup_timed_out` -> `_remove(force=True)`: Podman `rm -f --time 0`, Docker `rm -f`; then `status`; `container-stopped` or `SandboxExecError` | pass |
| No leftover | A stopped container kills PID 1 and every process; no cleanup exec is trusted | pass (live) |
| Stop idempotence | `_remove` returns `False` for an absent container; normal stop first `True`, second `False` | pass (live) |
| CLI semantics | `--timeout` 1..3600; empty argv and missing `--` exit 2; JSON keys `ok`, `lane`, `exit_code`, `timed_out`, `stdout`, `stderr`, `duration_ms`, `cleanup`; timeout success exits 124; stop failure exits 2 with the error object; normal command returns its own code | pass |
| Secret echo | Env values are not logged, stored or echoed by the envelope; command stdout/stderr is passed through by design; denial messages name the variable, not the value | pass |
| Packet hint | `_sandbox_packet_lines` returns the hint only when `sandbox_mode(root) == "container"`; local/readonly stay byte-identical | pass |
| Phase 4 closed | No agent CLI, model proxy, control-plane socket or in-container engine in this path; no network | pass |
| Image trust | `DEFAULT_IMAGE` remains the mutable tag `docker.io/library/python:3.12-slim` | **F-1** |
| Lock file mode | Creation uses `os.open(..., 0o600)`, but an existing lock file is not re-chmodded; the parent is chmod 0700 on every call | **F-3** |

The Phase 2 controls are unchanged: two bind mounts only, read-only root,
`--cap-drop=ALL`, `no-new-privileges`, `--userns=keep-id` (Podman) or explicit
`--user` (Docker), CPU/memory/PID/nofile limits, and `--network=none`.

## 4. Live probes

Host: Linux, rootless Podman 5.7.0, image present. Revision
`22f1b5c4f966e53c0583bf1fb52ff5f60c38bc6d`.

### 4.1 Tester suite, verified independently

```text
$ TEAMWORK_LIVE=1 .venv/bin/python -m pytest -q \
    tests/integration/test_sandbox_exec_live.py \
    tests/unit/test_sandbox_exec_env.py tests/unit/test_sandbox_exec_timeout.py \
    tests/unit/test_sandbox_cli.py
1 failed, 43 passed in 11.33s
```

The failure was **cross-probe interference, not a product defect**: this audit
ran its own container probe in parallel, and the test's
`before_names - set(_names()) == {NAME}` assertion saw both containers vanish.
Run alone at the same revision:

```text
$ TEAMWORK_LIVE=1 .venv/bin/python -m pytest -q \
    tests/integration/test_sandbox_exec_live.py -x -vv
tests/integration/test_sandbox_exec_live.py::test_live_exec_environment_timeout_cleanup_and_lock PASSED [100%]
1 passed in 21.15s
```

The Tester's record is therefore reproduced with its exact command at this
revision; the parallel run is disclosed above and is not counted as a pass.

### 4.2 Own session probe

A temporary team tree at `/tmp/opencode/sb3probe` with lane `L-9002`, a real
rootless Podman session, and the CLI from the branch. `podman inspect` on the
session:

```json
{"ro":true,"net":"none","user":"1000:100",
 "mounts":[{"Source":".../Runtime/Worktrees/SecurityAuditor/L-9002","Destination":"/workspace","RW":true},
           {"Source":".../Runtime/Lanes/L-9002/state","Destination":"/state","RW":true}],
 "secopt":["no-new-privileges"],
 "capdrop":["CAP_CHOWN","CAP_DAC_OVERRIDE","CAP_FOWNER","CAP_FSETID","CAP_KILL",
            "CAP_NET_BIND_SERVICE","CAP_SETFCAP","CAP_SETGID","CAP_SETPCAP",
            "CAP_SETUID","CAP_SYS_CHROOT"]}
```

Exactly two mounts; `ReadonlyRootfs=true`; `NetworkMode=none`; uid/gid
`1000:100`; capabilities dropped; no-new-privileges. The create-time
`Config.Env` contains only image defaults and the four `_session_env` values
(`HOME`, `TMPDIR`, `PATH`, `TEAMWORK_SANDBOX`); it does not contain `CI` or the
host sentinel, so the exec environment is separate from the create environment.

Successful exec with the fixed allowlist:

```text
$ teamwork sandbox exec --lane L-9002 --json --env CI=value -- sh -c \
    'echo CI=${CI:-missing}; echo SENT=${HOST_SENTINEL:-absent};
     cat /proc/net/dev | tail -n +3 | wc -l; ls -a /state;
     rm -f /state/.exec.lock; echo rm-ok'
{"ok": true, "lane": "L-9002", "exit_code": 0, "timed_out": false,
 "stdout": "CI=value\nSENT=absent\n1\n.\n..\nrm-ok\n",
 "stderr": "", "duration_ms": 174, "cleanup": "none"}
```

`CI=value` crossed; the host-only sentinel `HOST_SENTINEL` did not; the network
namespace has only loopback; `/state` does not contain `.exec.lock`; the
in-container `rm -f /state/.exec.lock` returned 0 and did not touch the host
file, which still existed at `Runtime/Lanes/L-9002/.exec.lock` (mode 0644 in
this probe because the contention helper had pre-created it; the CLI creates
new lock files 0600 and the parent directory is 0700).

Unknown name is denied before any runtime call:

```text
$ teamwork sandbox exec --lane L-9002 --json --env SAFE=value -- true
{"ok": false, "lane": "L-9002",
 "error": "exec environment variable 'SAFE' is not allowed: the name is not in the exec environment allowlist"}
exit 2; no lock file created
```

Contention: a host process held `flock` on `.exec.lock` for 7 s; the CLI waited
5.12 s and exited 2 with `another exec is running`.

Timeout under the 5 s contract:

```text
$ teamwork sandbox exec --lane L-9002 --timeout 1 --json -- sh -c 'sleep 300'
exit 124 in 1.45 s
{"ok": false, "lane": "L-9002", "exit_code": -1, "timed_out": true,
 "stdout": "", "stderr": "", "duration_ms": 1268, "cleanup": "container-stopped"}
$ podman ps -a --format '{{.Names}}' | grep teamwork-teamwork-l-9002
(no output)
```

`podman inspect` of the timed-out container: absent. No `sleep` process and no
container remained. Normal stop: first `True`, second `False`, status `absent`.

## 5. Findings

| ID | Severity | Finding | Owner |
|---|---|---|---|
| F-1 | **Medium** | The image is still the mutable tag `docker.io/library/python:3.12-slim`, not a digest; the container now executes repository commands with RW `/workspace`, so a tag move or registry compromise can run attacker code and tamper with the branch. | Developer / operator |
| F-2 | Low | `--env` values are placed in the host `podman exec -e NAME=VALUE` argv, visible to same-uid processes via `/proc/<pid>/cmdline` while the exec runs; shell history also records them. The allowlist keeps credential-shaped names out, but a value can still be sensitive. | Developer / operator |
| F-3 | Low | `exec_lock` creates a new lock file 0600 but does not re-chmod an existing one; a pre-created 0644 file stays 0644. The lane directory is chmod 0700 on every call, so other users cannot reach it. | Developer |
| F-4 | Low | `_remove` uses a 30 s runtime timeout; a wedged Podman can exceed the 5 s timeout budget on the cleanup error path. It is reported as `container-stop-failed` and exit 2, never as success. | Developer |
| F-5 | Info | The contract says SIGTERM to the exec client, 2 s wait, then SIGKILL; `subprocess.run` SIGKILLs the client immediately. The security invariant (unconditional container removal) holds and is faster; this is a text/implementation deviation, not a gap. | Architect / Developer |
| F-6 | Info | Docker is unit-tested but not live-probed on this host; its `rm -f` is immediate, but no live Docker claim is made. | Tester / operator |
| F-7 | Info | The 5 s exec lock is taken by the CLI, not enforced inside `SandboxBackend.exec`; a direct Python API caller that bypasses the CLI can race execs. Phase 3 lanes use the CLI. | Developer |

No high-severity finding is open.

## 6. Residual risks

- **Shared kernel.** A kernel or runtime escape defeats every control; hostile
  multi-tenant code needs a microVM (Kata/gVisor/Firecracker).
- **Image supply chain.** The tag is mutable (F-1); pulling and digest
  verification are operator responsibilities.
- **RW workspace and state.** Executed code can modify the branch and its own
  state by design; integrity depends on review and image trust.
- **Same-uid host exposure.** Rootless Podman runs as the operator's uid;
  `/proc` argv (F-2) and the host user's credentials are not a tenant boundary.
- **Arbitrary code is the feature.** Phase 3 deliberately runs repository
  commands; the boundary limits filesystem, network and privilege reach, not
  what the code does inside `/workspace` and `/state`.
- **Timeout stop bound.** Normal cleanup is under 5 s in the live probe; a
  wedged runtime can take up to the 30 s cleanup timeout and is reported as a
  failure (F-4).

## 7. Phase 2 findings F-4 and F-5

- **F-4 closed.** The exec environment is a fixed plus project allowlist, denial
  is applied before the union, values are literal only, the host environment is
  never inherited, and validation runs in the CLI and again in the backend
  before any runtime call. Live: `CI=value` present, `HOST_SENTINEL` absent,
  `SAFE` denied with exit 2 and no lock.
- **F-5 closed.** A timeout unconditionally removes the container with
  `rm -f --time 0` (Podman) / `rm -f` (Docker), then checks status and returns
  `container-stopped` or raises `SandboxExecError`; the CLI exits 124 on a
  stopped cleanup and 2 on a stop failure. Live: `sleep 300` with `--timeout 1`
  returned in 1.45 s, `cleanup=container-stopped`, and `podman ps -a` showed no
  container and no `sleep` process.

## 8. Verdict

**Pass for the Phase 3 exec delta at `22f1b5c4`.** The exec allowlist, literal
handling, host-only lock, timeout force-stop and CLI semantics hold in static
review and in an independent live probe. One medium supply-chain finding
(mutable image tag) and three low findings are recorded for their owners; none
is a Phase 3 merge blocker. Containers remain a namespace/cgroup boundary, not
a kernel boundary; hostile code still requires a microVM.
