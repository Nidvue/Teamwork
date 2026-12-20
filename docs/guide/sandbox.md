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
| `exec` | an `ExecResult` with `exit_code`, `stdout`, `stderr`, `duration_ms`, `timed_out`, `cleanup` | `SandboxExecError` for transport failure or a failed timeout cleanup |
| `status` | a `SessionStatus` with `backend`, `container`, `lane`, `state`, `exit_code`, `started_at` | never raises for an absent container; reports `absent` |
| `stop` | `True` when a container was removed, `False` when none existed | `SandboxExecError` for a transport failure |

- `create` runs `podman run -d` or `docker run -d` with the command
  `sleep infinity`, then polls until the container reports `running`. The session
  starts no agent CLI, no model client and no shell for the lane.
- `exec` runs the argv with working directory `/workspace`. A non-zero exit is a
  normal `ExecResult`, not an exception. Names pass the exec allowlist in §4.1;
  values are literal and are never read from the host environment. A timeout
  kills the host client and then stops the container, so no process survives;
  `cleanup` is `container-stopped`, or `container-stop-failed` with a
  `SandboxExecError` when the container was not proven gone.
- `status` maps the runtime state to `created`, `running`, `exited` or `absent`.
  A missing container is `absent` with `exit_code=null`, never an error.
- `stop` removes the container by name with `podman rm -f` or `docker rm -f`.
  A second `stop` on the same session returns `False` and raises nothing; both
  outcomes are success.
- `SandboxSession.to_dict()` has exactly `backend`, `isolation`, `container`,
  `lane`, `worktree`, `state`, `image`, `network`.

The session backend set is fixed for this phase: Podman first, Docker second.
`probe_backends()` lists Podman and Docker on Linux, macOS and Windows; it lists
`bwrap` only on Linux and Apple `container` only on macOS, so neither is a session
backend. `backend_for("auto")` probes readiness (`podman info`, `docker info`)
and picks the first available; `backend_for("podman")` and
`backend_for("docker")` resolve exactly one and never fall back. A binary on
`PATH` with a stopped daemon or machine is unavailable, and the error carries the
runtime's reason. `bubblewrap` and Apple `container` keep their Phase 1 one-shot
plans; they are not Phase 2/3 session backends.

### 2.1 Name and state

- The container name is deterministic:
  `teamwork-<slug(team)>-<lowercase lane>`, at most 63 characters and matching
  `^[a-z0-9][a-z0-9-]*[a-z0-9]$`. Team `Teamwork`, lane `L-0171` gives
  `teamwork-teamwork-l-0171`. The name is written to the lane record before
  create, so a supervisor restart or a reap can still remove the container.
- The state directory is `<team root>/Runtime/Lanes/<lane>/state`. On Linux and
  macOS it is created with mode `0700` before the mount. Windows cannot express
  that mode: `os.chmod` there only toggles the read-only bit, and
  `state.stat().st_mode & 0o777` reports `0o777` (observed on Python 3.13), so
  the directory keeps the ACL it inherits. The `0600` lock file in §3.1 has the
  same Windows limitation. The lane record stays at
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
$ teamwork sandbox auth [--image IMAGE] [--build] [--dry-run]
$ teamwork sandbox status --lane <run-id> [--json]
$ teamwork sandbox stop --lane <run-id> [--json]
$ teamwork sandbox exec --lane <run-id> [--env NAME=VALUE ...] [--timeout SECONDS] [--json] -- <command>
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
{"ok": true, "lane": "L-0171", "backend": "podman", "container": "teamwork-teamwork-l-0171", "state": "running", "exit_code": null, "state_dir": "/opt/teamwork/Runtime/Lanes/L-0171/state"}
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

### 3.1 `sandbox exec`

`teamwork sandbox exec` runs one tool command inside the lane session. The argv
after `--` is passed verbatim and is never shell-joined on the host; a shell runs
only when the command names one. The command's working directory is `/workspace`.

```console
$ teamwork sandbox exec --lane L-0171 -- pytest -q
$ teamwork sandbox exec --lane L-0171 --env CI=1 --timeout 600 --json -- make test
{"ok": true, "lane": "L-0171", "exit_code": 0, "timed_out": false, "stdout": "", "stderr": "", "duration_ms": 1210, "cleanup": "none"}
```

- `--env NAME=VALUE` is repeatable and literal. `NAME` must be a valid shell
  name; the value is used verbatim, with no `$VAR` expansion, shell evaluation or
  host lookup. Names pass the exec allowlist in §4.1; a denied or unknown name
  fails before any runtime call.
- `--timeout` is an integer from `1` to `3600` seconds, default `900`.
- The host holds an exclusive lock on
  `<team root>/Runtime/Lanes/<lane>/.exec.lock` from before the lane record is
  read until exec returns. The lock is `fcntl.flock` on POSIX and
  `msvcrt.locking` on Windows (the Windows arm is `d86cc52f`). That path is the
  parent of the state directory and is outside every mount, so the container
  cannot see or unlink it. A second exec waits up to 5 s, then exits `2` with
  `another exec is running`. The lock file is opened with mode `0600`; Windows
  has no POSIX mode bits, so it keeps its inherited NTFS ACL instead.
- At `ab1b6bbb` the lock imported `fcntl` unconditionally, so Windows
  `teamwork sandbox exec` failed with `ModuleNotFoundError: No module named
  'fcntl'` (exit `1`, traceback) before the lane record was read. `d86cc52f`
  supplies the `msvcrt` arm and updates the Windows `--user` and state-mode
  assertions; the missing module is one cause of the red Windows cells at
  `ab1b6bbb`.
- A timeout kills the host client and then calls `stop` unconditionally. A
  successful stop reports `"timed_out": true`, `"exit_code": -1`,
  `"cleanup": "container-stopped"` and exits `124`. A stop error or a
  still-running status reports `container-stop-failed` and exits `2` with the
  error object; a timed-out exec never reports success. No process or container is
  left behind, and the next exec reports the container absent until the lane is
  stopped or reaped.
- `--json` prints exactly `ok`, `lane`, `exit_code`, `timed_out`, `stdout`,
  `stderr`, `duration_ms` and `cleanup`; `ok` is true only for exit `0` with
  `timed_out` false. Without `--json`, captured stdout and stderr go to the same
  streams and a timeout adds `teamwork: exec timed out after <seconds>s` to
  stderr.
- Exit codes: `0` when `ok` is true; the command's own exit code otherwise;
  `124` for a cleaned-up timeout; `2` for a validation, transport, lock or
  cleanup error. No traceback is printed.
- The agent CLI, model client and model proxy stay on the host. Phase 4 is not
  enabled here.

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
- The create-time container environment is an allowlist, never a filtered host
  environment: `HOME=/state/home`, `TMPDIR=/tmp`, a fixed
  `PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin` and
  `TEAMWORK_SANDBOX=1`. `--allow-env NAME` adds one name explicitly only when
  `_exec_env_denial(NAME)` returns no reason: a reserved name, a `TEAMWORK_*`
  name, or a name matching `SENSITIVE_ENV_PREFIXES` or
  `SENSITIVE_ENV_SUBSTRINGS` is skipped silently, not raised as an error, even
  when it exists on the host. `scrub_env` strips every credential-named host
  variable unconditionally before `_container_env`, so no allowlist can re-admit
  one. The lane lifecycle passes no provider credential, token or key, and no
  host variable is copied by default.
- `DEFAULT_IMAGE` is `docker.io/library/python:3.12-slim` for a smoke run and
  `--image` overrides it. The image is an input, not a credential; this phase
  does not build an image.

### 4.1 Exec environment

The create-time `--allow-env` list and the exec-time `--env` list are separate.
The container's base environment is fixed at create; each `sandbox exec` call
adds its own literal pairs.

- The fixed exec allowlist is `EXEC_ENV_ALLOWLIST`: `CI`, `LANG`, `LC_ALL`,
  `LC_CTYPE`, `TZ`, `NO_COLOR`, `PYTHONHASHSEED`, `PYTHONUNBUFFERED` and
  `PYTHONDONTWRITEBYTECODE`.
- A project adds names with `SandboxExecEnvAllowlist` in `Settings.json` (a list)
  or `TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST` (comma-separated). The allowed set is
  the union of the fixed tuple and the project names.
- Denial wins over the union. `HOME`, `PATH`, `SHELL`, `USER`, `LOGNAME`,
  `LD_PRELOAD`, `LD_LIBRARY_PATH`, `PYTHONPATH`, `SSH_AUTH_SOCK`, `DOCKER_HOST`,
  `CONTAINER_HOST`, every `TEAMWORK_*` name, and every name matching
  `SENSITIVE_ENV_PREFIXES` or `SENSITIVE_ENV_SUBSTRINGS` is denied even when the
  project lists it. Unknown names are denied too. Validation runs before any
  runtime call, and `exec` re-validates the union so a direct API caller cannot
  bypass it.
- `TEAMWORK_EXEC_TOKEN` is host-generated and can never be set by a caller.
- Values are never logged, stored in the lane record or echoed by the JSON
  envelope.

## 5. Hardening flags

`create` passes these flags and the argv is pinned per backend by unit tests:

| Control | Podman | Docker |
|---|---|---|
| root filesystem | `--read-only` | `--read-only` |
| tmpfs | `--tmpfs /tmp`, `--tmpfs /run` | same |
| capabilities | `--cap-drop=ALL` | `--cap-drop=ALL` |
| privilege escalation | `--security-opt=no-new-privileges` | same |
| identity | `--userns=keep-id` | `--user <uid>:<gid>` where `os.getuid()`/`os.getgid()` exist (POSIX); omitted on Windows |
| CPU | `--cpus 2` | same |
| memory | `--memory 2g` | same |
| PIDs | `--pids-limit 512` | same |
| open files | `--ulimit nofile=1024:1024` | same |
| network | `--network=none` | same |
| init | none | `--init` |
| command | `sleep infinity` | same |

The four numbers (2 CPUs, 2g, 512 PIDs, 1024 open files) are the frozen defaults;
a caller may override them and the argv follows. `--network=none` is the only
Phase 2/3 policy: host networking, a published port and a proxy endpoint are
refused. Podman runs rootless with keep-id so the mounted worktree keeps its
owner; Docker adds `--init` to reap the container's children and passes `--user`
only where `os.getuid()` exists. On Windows that flag is absent, so a Windows
Docker container runs as the image's default user, not the host UID/GID.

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

With `SandboxMode=container`, the lane packet adds one line after the host/model
line so the lane routes tool commands through the session:

```text
Sandbox: container teamwork-teamwork-l-0171. Run every repository command through: teamwork sandbox exec --lane L-0171 -- <command>
```

A `local` or `readonly` packet has no such line and is byte-identical to before.
The line names the lane's deterministic container and the exact entry point; the
agent host remains outside the container. The exec lock behind that entry point
is `fcntl.flock` on POSIX and `msvcrt.locking` on Windows, so the line is usable
on all three hosts once the `d86cc52f` lock fix is in the tree.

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
before Phase 4.

### 6.1 Agent plane: `SandboxMode=bwrap`

`SandboxMode=bwrap` is the Linux agent-plane mode. It is separate from the
Podman session: the lane wrapper, the agent CLI, the model client and every tool
command run inside one bubblewrap jail, and no OCI session is created. The
decision is D-20261205-Architect (Architecture 24.10).

`bwrap` is Linux-only. `probe` does not list it on macOS or Windows, and a lane
configured with `SandboxMode=bwrap` cannot start there: the binary is absent
(`shutil.which("bwrap")` is `None`), and the start fails with the operating
system's file-not-found error (Windows: `FileNotFoundError: [WinError 2] The
system cannot find the file specified`) instead of falling back to `local`.
The lane launcher passes `die_with_parent=False`, so the jail carries no
`--die-with-parent` flag.

- The jail runs `bwrap --unshare-all --new-session --clearenv --share-net` with
  the task worktree at `/workspace` (read-write), the lane state at `/state`
  (read-write), the host system roots read-only, the opencode install read-only,
  the opencode config read-only at `/state/home/.config/opencode`, and the
  project venv and `src` read-only. The host home, the project root, the other
  worktrees and the team state are absent.
- `HOME=/state/home`, `TMPDIR=/tmp`, `PYTHONPATH=/workspace/src:<engine src>`,
  `PATH` is the bound toolchain, and `TEAMWORK_SANDBOX=1`; the host environment
  is cleared. The cwd is `/workspace`.
- `--share-net` is required for the model API. The network is the one shared
  host resource; the model key stays in the read-only opencode config the agent
  already needs.
- The wrapper writes `<state>/outcome.json`; `lane status`, `lane wait` and
  `lane reap` read it. The run record carries `sandbox_backend=bwrap`,
  `sandbox_state` and `cwd`.
- `SandboxMode=bwrap` with no `bwrap` binary fails the lane start; it never
  falls back to `local`. `lane stop` kills the jail; a second stop is a no-op.
- `lane status` is the bwrap surface. `sandbox status` remains the Podman
  session surface.
- The host kernel and the network are shared. The mode is a process jail, not a
  container and not a microVM; Phase 4 remains the container-agent path.

### 6.2 Agent plane: `SandboxMode=agent-container`

`SandboxMode=agent-container` is the container agent-plane mode. The lane
wrapper, the agent CLI, the model client and every tool command run inside one
Docker container; the host runs only the supervisor and the ledger.

Setup, once:

```console
$ docker build -f Dockerfile.agent -t teamwork-agent:local .
$ teamwork sandbox auth --build        # interactive `opencode auth login`, once
```

`teamwork sandbox auth` mounts the team's persistent `Runtime/AgentAuth` volume at
`/state/home` and runs `opencode auth login` in the agent image. Lanes mount only
its `.local/share/opencode/auth.json` read-only; every other file under
`~/.local/share/opencode` is the lane's own state, so parallel lanes do not share
a session database. The credential lands in the team tree, never in the
repository and never in the image. Every later lane reuses it.

Enable the mode in the team's `Settings.json` (or export
`TEAMWORK_SANDBOX_MODE=agent-container` for one run):

```json
{ "SandboxMode": "agent-container" }
```

The lane runs `docker run --rm` with a deterministic per-lane name
(`teamwork-<team>-<lane>`), `--network=bridge`, `--cap-drop=ALL`,
`--security-opt=no-new-privileges`, `--read-only` root, `--tmpfs /tmp`,
`--tmpfs /run`, and these mounts:

| Host | Container | Mode | Why |
|---|---|---|---|
| the whole project | `/project` | rw | git, `.pi` team tree and the task worktree in one mount |
| `Runtime/Lanes/<lane>/state` | `/state` | rw | lane log, outcome and `HOME` |
| `Runtime/AgentAuth/.local/share/opencode/auth.json` | `/state/home/.local/share/opencode/auth.json` | ro | one provider login, reused by every lane |

`HOME=/state/home`, `TEAMWORK_ROOT=/project/.pi/Teamwork/Teams/<team>`,
`TEAMWORK_TEAM=<team>` and `TEAMWORK_SANDBOX=1`; no host variable crosses the
boundary. The lane packet is generated on the host and rewritten to container
paths: the project prefix becomes `/project`, and the CLI line becomes
`teamwork` or `python /project/.../scripts/teamwork.py` when the branch carries
its own engine. There is no `sandbox exec` hop; the agent runs `tw` directly.

`git worktree add` normally records an absolute host path. `branch start` and
the lane launcher rewrite both the worktree `.git` file and
`.git/worktrees/<name>/gitdir` to relative paths, so a worktree created inside
the container works on the host and the reverse (pilot probe).

The image is `teamwork-agent:local` (`Dockerfile.agent`): Debian slim, git,
git-lfs, make, ripgrep, the teamwork package, pytest/ruff/mypy, and one
self-contained OpenCode 1.19.6 Linux binary. Measured 792 MB uncompressed; the
OpenCode binary is 216 MB of that. The auth credential is not in the image.

Two parallel lanes are two containers with two names and two state directories;
they share the project mount read-write, so the board's one-writer rules still
decide who writes a file. `lane stop`, a timeout and reap call `docker stop` by
the recorded name; `--rm` removes the container.

## 7. Phase boundary

| Phase | Runs in the container | Status |
|---|---|---|
| 2 | Lifecycle only; the lane wrapper stays on the host | Enabled |
| 3 | Tool commands, through `sandbox exec`; the agent host stays outside | Enabled |
| 4 | The agent CLI and its model client, in one lane container | Enabled (`agent-container`, pilot) |

Phase 2 creates, inspects and removes the container. Phase 3 adds the exec entry
point: repository and tool commands run inside the session through
`teamwork sandbox exec`, while the lane wrapper, agent host, agent CLI and model
client stay outside. The exec environment is allowlisted (§4.1), execs are
serialized by the host-only lock (§3.1), and every timeout removes the container.
Phase 4 runs the agent CLI and model client inside one container
(`agent-container`); the host keeps the supervisor and the ledger. The mode is a
pilot: the control plane shares the writable project mount, so it isolates the
host filesystem and process table, not the team's records. The container remains
a namespace and cgroup boundary, not a kernel boundary; hostile code needs the
microVM tier.

## 8. Images

The default image is a smoke-run image; a real project should use its own dev
image with the toolchain the project needs, pinned by digest:

```console
$ teamwork sandbox run --image ghcr.io/acme/dev@sha256:<digest> -- make test
```

Do not use `:latest` in an enterprise lane. Build the project image in CI or use
a digest-pinned base; `teamwork sandbox auth --build` is the only builder, and it
builds `Dockerfile.agent` into the default agent image.

The agent image is deliberately one layer per tool: Debian slim, the project
package from a wheel, pytest/ruff/mypy from the index, and the single OpenCode
Linux binary. The npm package's 412 MB tree is not copied; only the 216 MB
self-contained binary is. Reproducibility comes from the pinned
`opencode-ai@1.19.6` and base images pinned by `@sha256` digest in
`Dockerfile.agent` (`node:22-slim@sha256:...` and `python:3.11-slim@sha256:...`).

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
| `agent-container` | namespaces, mounts, caps, cgroups, read-only root | trusted code; the project mount is read-write, so the team records are not separated |
| Podman/Docker one-shot | namespaces, mounts, caps, cgroups | a manual smoke test |
| bubblewrap | namespaces, no daemon | Linux, trusted host toolchain |
| Apple `container` | one lightweight VM per container | macOS 26 Apple silicon, stronger local boundary |
| Kata/gVisor/Firecracker | microVM or user-space kernel | actively hostile multi-tenant code on Linux |

A kernel or runtime escape is outside the container boundary. Use the microVM
tier when the threat model is hostile code; the macOS/Windows client backends
cannot provide that same tier locally.

Apple `container` is available only on macOS 26 on Apple silicon; on Intel or
older macOS the probe reports `Apple container requires Apple silicon` or
`Apple container requires macOS 26 or later`. Windows probes only Podman and
Docker: it has no bubblewrap backend and no Apple `container` backend. Its
Phase 3 `sandbox exec` lock uses `msvcrt.locking` (`d86cc52f`); at `ab1b6bbb`
the unconditional `fcntl` import failed there with `ModuleNotFoundError`.

## 11. Current implementation and validation

The Phase 1 operators remain: `probe`, per-platform selection, the hardened
one-shot plan, `run` and explicit `bootstrap`. Phase 2 adds the per-lane session
lifecycle and the three additive lane-record keys. Phase 3 adds `sandbox exec`,
the fixed and project exec allowlists, the host-only `.exec.lock` serialization
and fail-closed timeout cleanup. The session uses the same hardened flags as the
one-shot plan.

Live validation on NixOS Linux x86_64 with rootless Podman 5.7.0, bubblewrap
0.11.0 and Docker CLI 29.5.3 measured: only `/workspace` and `/state` mounted,
host project root absent, root read-only, no unlisted environment variable,
`--network=none`, zero effective capabilities, `cpu.max=200000 100000`,
`memory.max=2147483648`, `pids.max=512`, and the command exit code returned. In
that run Docker was reported unavailable because its daemon was not running. The
live tests run with `TEAMWORK_LIVE=1 pytest tests/integration/test_sandbox_flow.py`
and are skipped by default; they prove runtime isolation, not a kernel boundary.

The `agent-container` pilot was validated on Windows 11 with Docker 29.10.1
(Linux 6.x guest) at 2026-12-06:

- `docker run` with the lane plan mounted only the project at `/project`, the
  lane state at `/state` and the auth volume; `host-secret.txt` outside the
  project was absent, the root filesystem was read-only, and `/project` was
  writable.
- `teamwork board` and `teamwork branch start` ran inside the container against
  the mounted team tree. The worktree created inside the container
  (`Runtime/Worktrees/Developer/T-0020`, relative `.git` and relative
  `gitdir`) was readable and removable from the host afterwards.
- A full lane (`lane start`, `teamwork.lanerun`, `opencode run`) ran inside the
  container and wrote its log and `outcome.json` back to the lane state; the
  free default model answered and exited 0. A configured provider needs the
  one-time `teamwork sandbox auth` login.
- The image measured 792 MB uncompressed; no credential is baked in.

## 12. References

- [Podman machine init](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html) - accessed 2026-12-04
- [Podman Desktop](https://podman-desktop.io/) - accessed 2026-12-04
- [apple/container](https://github.com/apple/container) - accessed 2026-12-04
- [bubblewrap](https://github.com/containers/bubblewrap) - accessed 2026-12-04
- [Docker subscription agreement](https://www.docker.com/legal/docker-subscription-service-agreement/) - accessed 2026-12-04
