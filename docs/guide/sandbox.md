# Sandboxed execution

Owner: Architect.

Related: [CLI reference](cli.md), [configuration](configuration.md)

## 1. What this is

A task keeps its git worktree. The sandbox is the execution boundary around that
worktree: the commands see only the task tree and a per-lane state directory, not
the project root, `.pi`, `HOME`, SSH keys or the container socket.

There are two entry points to the same hardened plan:

| Entry point | Lifetime | Used by |
|---|---|---|
| `teamwork sandbox run` | one command, then the container exits | an operator smoke test |
| `SandboxMode=container` | one session per lane: create, exec, status, stop | the lane supervisor |

The host `teamwork` engine remains the control plane. The sandbox is the data
plane. Containers isolate mount, PID, network and user namespaces; they share the
host kernel and are **not** a hard security boundary for actively hostile code.

## 2. The per-lane session

`src/teamwork/sandbox.py` defines the lifecycle. A session is a `SandboxSession`
value; the operations are `create`, `exec`, `status` and `stop`.

| Operation | Result | Failure |
|---|---|---|
| `create` | a started container, returned only after `status` says `running` | `SandboxCreateError` (a `SandboxUnavailable`) |
| `exec` | an `ExecResult` with `exit_code`, `stdout`, `stderr`, `duration_ms`, `timed_out` | `SandboxExecError` only for transport failure |
| `status` | a `SessionStatus` with `backend`, `container`, `lane`, `state`, `exit_code`, `started_at` | never raises for an absent container; reports `absent` |
| `stop` | `True` when a container was removed, `False` when none existed | `SandboxExecError` for a transport failure |

- `create` runs `podman run -d` or `docker run -d` with the command
  `sleep infinity`, then polls until the container reports `running`. The session
  starts no agent CLI, no model client and no shell for the lane.
- `exec` runs the argv with working directory `/workspace`. A non-zero exit is a
  normal `ExecResult`, not an exception. A timeout kills that exec and returns
  `exit_code=-1` with `timed_out=true`. The optional `env` mapping is literal:
  each pair is passed as `-e name=value` on Podman or `--env name=value` on
  Docker, and no value is read from or merged with the host environment.
- `status` maps the runtime state to `created`, `running`, `exited` or `absent`.
  A missing container is `absent` with `exit_code=null`, never an error.
- `stop` removes the container by name with `podman rm -f` or `docker rm -f`.
  A second `stop` on the same session returns `False` and raises nothing; both
  outcomes are success.
- `SandboxSession.to_dict()` has exactly `backend`, `isolation`, `container`,
  `lane`, `worktree`, `state`, `image`, `network`.

The backend set is fixed for this phase: Podman first, Docker second, on every
platform. `backend_for("auto")` probes readiness (`podman info`, `docker info`)
and picks the first available; `backend_for("podman")` and
`backend_for("docker")` resolve exactly one and never fall back. A binary on
`PATH` with a stopped daemon or machine is unavailable, and the error carries the
runtime's reason. `bubblewrap` and Apple `container` keep their Phase 1 one-shot
plans; they are not Phase 2 session backends.

### 2.1 Name and state

- The container name is deterministic:
  `teamwork-<slug(team)>-<lowercase lane>`, at most 63 characters and matching
  `^[a-z0-9][a-z0-9-]*[a-z0-9]$`. Team `Teamwork`, lane `L-0171` gives
  `teamwork-teamwork-l-0171`. The name is written to the lane record before
  create, so a supervisor restart or a reap can still remove the container.
- The state directory is `<team root>/Runtime/Lanes/<lane>/state`, created with
  mode `0700` before the mount. The lane record stays at
  `<team root>/Runtime/Lanes/<lane>.json`; the state directory is its sibling.
- The worktree must resolve inside `Runtime/Worktrees/` and the state inside
  `Runtime/Lanes/`. A path outside its tree is a `ValueError` before any runtime
  call, so a mistyped record cannot mount the project root.

## 3. Commands

```console
$ teamwork sandbox probe [--backend auto|podman|docker|bwrap|apple-container] [--json]
$ teamwork sandbox run [--backend NAME] [--worktree PATH] [--state PATH] [--image IMAGE] \
    [--network none|bridge] [--memory 2g] [--cpus 2] [--pids 512] [--allow-env NAME] \
    [--dry-run] -- CMD...
$ teamwork sandbox bootstrap [--backend NAME] [--offline PATH] [--vm-image PATH] [--dry-run | --yes] [--json]
$ teamwork sandbox status --lane <run-id> [--json]
$ teamwork sandbox stop --lane <run-id> [--json]
```

`teamwork sandbox status --lane L-0171` reads the lane record and reports the
session:

```console
$ teamwork sandbox status --lane L-0171
L-0171 podman teamwork-teamwork-l-0171 running
```

`--json` prints one object with seven keys and nothing else:

```console
$ teamwork sandbox status --lane L-0171 --json
{"ok": true, "lane": "L-0171", "backend": "podman", "container": "teamwork-teamwork-l-0171", "state": "running", "exit_code": null, "state_dir": "/home/pingz/Code/Nidvue/Teamwork/.pi/Teamwork/Teams/Teamwork/Runtime/Lanes/L-0171/state"}
```

`state` is `created`, `running`, `exited` or `absent`; `exit_code` is an integer
or `null`; `state_dir` is the absolute path recorded at create. The text form
prints `<lane> <backend> <container> <state>` and no other stdout; `ok`,
`exit_code` and `state_dir` are JSON-only fields.

`teamwork sandbox stop --lane L-0171` removes the container:

```console
$ teamwork sandbox stop --lane L-0171
L-0171 teamwork-teamwork-l-0171 removed
$ teamwork sandbox stop --lane L-0171
L-0171 teamwork-teamwork-l-0171 absent
```

`--json` prints one object with four keys:

```console
$ teamwork sandbox stop --lane L-0171 --json
{"ok": true, "lane": "L-0171", "container": "teamwork-teamwork-l-0171", "stopped": true}
```

`stopped` is `true` when a container was removed and `false` when it was already
absent; both exit `0`. The second stop is a no-op, not an error.

An unknown lane, a lane whose record has no `sandbox_backend`, and a teardown
failure all exit `2` with exactly one error object and no traceback:

```console
$ teamwork sandbox status --lane L-9999 --json
{"ok": false, "lane": "L-9999", "error": "unknown lane L-9999"}
```

With `--json` that object is the only stdout line. Without `--json` stdout is
empty and the same one-line message goes to stderr. A lane started in `local` or
`readonly` mode has no session and reports
`{"ok": false, "lane": "L-0171", "error": "lane has no sandbox session"}`.

`probe` reads the version and asks each OCI runtime for readiness; a CLI with a
stopped daemon or machine is reported unavailable with the reason. It starts no
container. `run --dry-run` prints the exact argv and starts nothing. `run`
returns the command's exit code. `bootstrap` is a dry run by default; `--yes` is
the explicit consent that executes the printed commands, and `init` never
installs a runtime.

## 4. Mount, environment and image contract

Exactly two host paths are mounted:

| Host source | Container target | Mode |
|---|---|---|
| task worktree | `/workspace` | read-write |
| `Runtime/Lanes/<lane>/state` | `/state` | read-write |

- The root filesystem is read-only. Exactly four paths are writable:
  `/workspace`, `/state`, `/tmp` and `/run`; `/tmp` and `/run` are writable
  tmpfs. A write to `/etc`, `/`, `/home` or any other path fails.
- Forbidden sources are the project root, `.pi`, `$HOME`, `~/.ssh`, `~/.gnupg`,
  the git common directory, the Podman or Docker socket
  (`/run/user/<uid>/podman/podman.sock`, `/var/run/docker.sock`), `/proc`,
  `/sys` and any host environment file. No other bind mount, named volume,
  device or socket is allowed.
- The container environment is an allowlist, never a filtered host environment:
  `HOME=/state/home`, `TMPDIR=/tmp`, a fixed
  `PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin` and
  `TEAMWORK_SANDBOX=1`. `--allow-env NAME` adds one name explicitly; the lane
  lifecycle passes no provider credential, token or key, and no host variable is
  copied by default.
- `DEFAULT_IMAGE` is `docker.io/library/python:3.12-slim` for a smoke run and
  `--image` overrides it. The image is an input, not a credential; this phase
  does not build an image.

## 5. Hardening flags

`create` passes these flags and the argv is pinned per backend by unit tests:

| Control | Podman | Docker |
|---|---|---|
| root filesystem | `--read-only` | `--read-only` |
| tmpfs | `--tmpfs /tmp`, `--tmpfs /run` | same |
| capabilities | `--cap-drop=ALL` | `--cap-drop=ALL` |
| privilege escalation | `--security-opt=no-new-privileges` | same |
| identity | `--userns=keep-id` | `--user <uid>:<gid>` |
| CPU | `--cpus 2` | same |
| memory | `--memory 2g` | same |
| PIDs | `--pids-limit 512` | same |
| open files | `--ulimit nofile=1024:1024` | same |
| network | `--network=none` | same |
| init | none | `--init` |
| command | `sleep infinity` | same |

The four numbers (2 CPUs, 2g, 512 PIDs, 1024 open files) are the frozen defaults;
a caller may override them and the argv follows. `--network=none` is the only
Phase 2 policy: host networking, a published port and a proxy endpoint are
refused. Podman runs rootless with keep-id so the mounted worktree keeps its
owner; Docker runs with an explicit UID/GID because it may be rootful, and adds
`--init` to reap the container's children.

## 6. Lane integration

`SandboxMode=container` is the only mode that creates a session. The sequence is:

1. The lane record is written with the three sandbox keys before create: the
   resolved backend, the deterministic container name and the absolute state
   path. A crash after the runtime starts therefore leaves the name for reap.
2. The task worktree is resolved or created through `branch start`; a lane with
   no worktree fails closed, because there is nothing to mount.
3. `create` starts the container. Only then does the host wrapper start.

| Lane record key | Type | Value |
|---|---|---|
| `sandbox_backend` | string | `podman` or `docker`, written before create |
| `sandbox_container` | string | `teamwork-<team>-<lane>`, written before create and kept after failure |
| `sandbox_state` | string | absolute `Runtime/Lanes/<lane>/state` path, written before create |

The keys are additive: a `local` or `readonly` lane record carries none of them
and is unchanged. After teardown the record keeps the keys for audit; only
`status` reports `absent`.

Teardown runs on every terminal path: normal finish, `lane stop`, reap of a dead
lane, and a supervisor timeout. The stop path reads `sandbox_container`; if it is
empty (an older record) it derives `container_name(team, lane)`. A lane with none
of the three keys is left alone, so a local record never makes a runtime call.
Teardown is idempotent by name, and a missing container is success.

The fail-closed rule is absolute. When `SandboxMode=container` is configured and
no backend is ready, lane start fails; `local` is never substituted, and the
error names the backend reason. A create that exits non-zero or times out (30 s
default) stops any partial container, keeps `sandbox_container` in the failed
record, releases the provider slot, sets the lane `failed`, appends the ledger
record `lane.sandbox.create-failed`, and exits `2`. No host wrapper starts and no
command runs locally. The host wrapper itself stays on the host in every phase
below Phase 3.

## 7. Phase boundary

| Phase | Runs in the container | Status |
|---|---|---|
| 2 | Nothing but lifecycle health checks; the lane wrapper stays on the host | Enabled |
| 3 | Tool commands, through `exec`; the agent host stays outside | Not enabled |
| 4 | The agent CLI and its model proxy | Not enabled |

Phase 2 creates, inspects and removes the container; `exec` is used only by
`sandbox status`, health checks and lifecycle tests. It does not move the agent
CLI, a model client or a shell for the lane inside the container. The
agent-in-container step and the model proxy are Phase 4 work and are not enabled
here. The container remains a namespace and cgroup boundary, not a kernel
boundary.

## 8. Images

The default image is a smoke-run image; a real project should use its own dev
image with the toolchain the project needs, pinned by digest:

```console
$ teamwork sandbox run --image ghcr.io/acme/dev@sha256:<digest> -- make test
```

Do not use `:latest` in an enterprise lane. Build the project image in CI or use
a digest-pinned base; the sandbox does not build images.

## 9. Bootstrap

| Host | Install path |
|---|---|
| Linux | The available package manager (`apt-get`, `dnf`, `pacman`, `apk`, `zypper`) with `sudo -n` |
| macOS | `brew install podman`, then `podman machine init` and `podman machine start`; Apple `container` from Apple's signed package |
| Windows | `winget install RedHat.Podman`, then `podman machine init` and `start` on WSL2 |
| NixOS | `virtualisation.podman = true;` in `configuration.nix` provides `policy.json` and `registries.conf` before the first pull |
| Offline | `--offline <installer>`; `--vm-image <path>` for a local machine image |

The first `podman machine start` downloads the VM image. The machine is shared
by all lanes; a container is created per lane. `--yes` does not raise privileges;
a command that needs an interactive sudo prompt fails and prints the exact
command for the operator to run.

## 10. Security boundary

| Backend | Boundary | Suitable for |
|---|---|---|
| Podman/Docker session | namespaces, mounts, caps, cgroups | semi-trusted agent commands and prompt-injected code |
| Podman/Docker one-shot | namespaces, mounts, caps, cgroups | a manual smoke test |
| bubblewrap | namespaces, no daemon | Linux, trusted host toolchain |
| Apple `container` | one lightweight VM per container | macOS 26 Apple silicon, stronger local boundary |
| Kata/gVisor/Firecracker | microVM or user-space kernel | actively hostile multi-tenant code on Linux |

A kernel or runtime escape is outside the container boundary. Use the microVM
tier when the threat model is hostile code; the macOS/Windows client backends
cannot provide that same tier locally.

## 11. Current implementation and validation

The Phase 1 operators remain: `probe`, per-platform selection, the hardened
one-shot plan, `run` and explicit `bootstrap`. Phase 2 adds the per-lane session
lifecycle, the two lane subcommands and the three additive lane-record keys. The
session uses the same hardened flags as the one-shot plan.

Live validation on NixOS Linux x86_64 with rootless Podman 5.7.0, bubblewrap
0.11.0 and Docker CLI 29.5.3 measured: only `/workspace` and `/state` mounted,
host project root absent, root read-only, no unlisted environment variable,
`--network=none`, zero effective capabilities, `cpu.max=200000 100000`,
`memory.max=2147483648`, `pids.max=512`, and the command exit code returned. In
that run Docker was reported unavailable because its daemon was not running. The
live tests run with `TEAMWORK_LIVE=1 pytest tests/integration/test_sandbox_flow.py`
and are skipped by default; they prove runtime isolation, not a kernel boundary.

## 12. References

- [Podman machine init](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html) - accessed 2026-12-04
- [Podman Desktop](https://podman-desktop.io/) - accessed 2026-12-04
- [apple/container](https://github.com/apple/container) - accessed 2026-12-04
- [bubblewrap](https://github.com/containers/bubblewrap) - accessed 2026-12-04
- [Docker subscription agreement](https://www.docker.com/legal/docker-subscription-service-agreement/) - accessed 2026-12-04
