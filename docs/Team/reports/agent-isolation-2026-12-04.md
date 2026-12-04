# Agent isolation: Docker-like execution without Docker Desktop

Owner: Architect. Date: 2026-12-04.
Related: [Architecture](../Architecture.md).

## 1. The question

The current lane model gives each task a git worktree, but the agent process
still runs on the host with the host filesystem and process table. Worktrees are
a git concurrency tool, not a security boundary. The question is what to run the
agents in so that filesystem, process, and network access are isolated, while
staying lightweight and available on macOS, Windows and Linux.

## 2. What exists today

`src/teamwork/sandbox.py` has a Docker-shaped path, but it is not a usable agent
sandbox:

- `launcher_for_mode("container")` maps to `SandboxLauncher(sandbox_mode="docker")`
  and always calls the `docker` binary; Podman is not detected.
- `build_docker_argv` runs `docker run --rm` for one command, mounts the project
  root rather than the task worktree, and passes no CPU, memory, PID or user
  namespace controls.
- It sets `--network=none` and scrubs provider credentials, so an agent host CLI
  inside that container cannot reach its model API and cannot work.
- `launcher_for_mode("readonly")` only sets `PYTHONDONTWRITEBYTECODE` and
  `GIT_OPTIONAL_LOCKS`; it is not read-only and must not be described as one.
- `lanes.py` uses the adapter only when a `SandboxMode` is configured; the
  default `local` path has no isolation.

The worktree itself should stay: it is the cheap branch, commit and merge unit,
and the host must keep git, the ledger, reviews and merges outside the sandbox.
The sandbox mounts one worktree; the approval and record path stays on the host.

## 3. Options

| Option | Filesystem / process isolation | Weight | macOS / Windows / Linux | Install and licence | Fit with agent toolchains |
|---|---|---|---|---|---|
| Rootless OCI via Podman, Docker fallback | Mount, PID, network, user namespaces; read-only root; per-container limits | No VM on Linux; one shared VM on macOS/Windows | Yes: native Linux, `podman machine` on macOS/Windows | Apache-2.0; package managers and Podman Desktop | OCI image carries the host CLI and the project toolchain |
| bubblewrap (`bwrap`) | Linux mount, PID, user, network namespaces; no daemon | Smallest: one C binary, no VM | Linux only | Distro package; unprivileged user namespaces must be enabled | Reuses host binaries through read-only binds |
| Apple `container` | One lightweight VM per container; stronger than namespaces | Sub-second boot on Apple silicon | macOS 26+, Apple silicon only | Apache-2.0; Apple installer | OCI images; Swift-native runtime |
| Docker Desktop / Docker Engine | Namespaces; one shared VM on macOS/Windows | Heavier; Desktop runs a daemon and VM | Yes | Docker Desktop needs a paid subscription above 250 employees or US$10M revenue; Engine on Linux is free | OCI image, mature tooling |
| Windows Sandbox | Hyper-V VM with its own kernel | 2 GB minimum, one instance at a time | Windows Pro/Enterprise only | Built in on supported editions | Disposable desktop VM, not per-agent automation |
| AppContainer / restricted token | Process, ACL and network capability isolation | Light | Windows only | Win32 APIs; no simple CLI | Hard to give a dynamic toolchain the capabilities it needs |
| gVisor | User-space kernel; no host kernel for the workload | ~50-200 MB and 10-30% syscall tax | Linux only | Open source; runsc runtime | Good OCI compatibility; not a macOS/Windows client answer |
| Kata Containers | VM per workload with a guest kernel | ~128 MB+ per VM | Linux/KVM only | Open source; container runtime | Stronger boundary; server/CI tier |
| Firecracker microVM | Dedicated guest kernel, KVM | ~125 ms boot, small idle footprint | Linux/KVM only | Open source | Strongest local boundary; Linux server only |
| WebAssembly | WASI capability sandbox | Very light | Yes | Runtimes vary | Not viable for arbitrary compilers, native tools and git |
| Remote/cloud sandbox | Provider-managed VM/container | Network round trip | Browser/API | Vendor service | External data and availability; not local/offline |

The unavoidable platform fact: **Linux containers need the Linux kernel. macOS
and Windows therefore need a Linux VM for OCI containers.** There is no single
no-VM, lightweight, cross-platform Linux-container runtime. The practical choice
is one shared VM per host (Podman machine) with one lightweight container per
agent task, not one VM per agent.

## 4. Recommendation

**Adopt a Podman-first, OCI-compatible execution sandbox, with worktrees kept as
the workspace unit. Use Docker as a compatible fallback, bubblewrap as an
optional Linux fast path, Apple `container` as an optional macOS 26 fast path,
and a microVM tier only for hostile-code workloads.**

Why Podman first:

- It is Apache-2.0 and has no daemon; on Linux each container is a direct
  fork/exec into user namespaces, so the per-agent cost is container-level, not
  VM-level.
- On macOS and Windows, `podman machine` runs one small Linux VM shared by all
  lanes; per-agent containers stay lightweight, and the VM is not per agent.
- The CLI is Docker-compatible, so an existing Docker installation can be the
  fallback without a second image format.
- It avoids making Docker Desktop's commercial licence the enterprise
  prerequisite.

The primary isolation target is the **tool command execution** (the code the
agent runs), mounted on a single task worktree. The stronger target, and the one
that truly isolates the agent from host files and processes, is **the agent host
CLI itself inside the container**, with the host `teamwork` engine outside as a
narrow control plane. That is a two-phase migration, not one flag.

## 5. Target architecture

### 5.1 Unit of isolation

One long-lived container per task lane, not `run --rm` per command:

- mount `<task worktree>` at `/workspace` read-write;
- mount a per-lane `<lane state>` at `/state` read-write for logs and artifacts;
- do **not** mount the project root, `.pi/`, `$HOME`, the SSH directory or the
  Docker/Podman socket;
- run as the invoking UID (`--userns=keep-id` on Podman, explicit `--user` on
  Docker) so files created in the worktree remain owned by the host user;
- `--read-only` root, `--tmpfs /tmp`, `--tmpfs /run`;
- `--cap-drop=ALL`, `--security-opt=no-new-privileges`, `--pids-limit`,
  `--memory`, `--cpus`, `--ulimit nofile`;
- one network policy: `none` for test/build commands; if the agent itself runs
  inside, only the model-proxy endpoint is reachable, never host networking;
- secrets arrive as a 0400 file or a proxy token, never as host environment
  variables;
- `stop`/`rm` on lane end, with the container id in the lane record.

### 5.2 Control plane and data plane

The host `teamwork` engine remains the control plane: task queue, leases,
reviews, ledger, merge. The container is the data plane. The agent inside gets a
narrow socket or HTTP API for task state and evidence upload; it does not get
the ledger file or the review command. This is what prevents a prompt-injected
agent from editing its own verdict.

### 5.3 Runtime abstraction

A `SandboxBackend` protocol with `probe`, `create`, `exec`, `stop` and `status`,
resolved in this order:

1. `podman` (rootless; `podman machine` on macOS/Windows);
2. `docker` (only if already installed; no requirement to install Desktop);
3. `bwrap` on Linux (optional, no-daemon fast path);
4. `apple-container` on macOS 26 Apple silicon (optional, VM per container);
5. unsupported: fail closed for `SandboxMode=container` or `vm`.

`teamwork sandbox probe` and `teamwork doctor` must report the selected backend,
its isolation properties and why it is unavailable. A configured sandbox that
cannot be created is a red gate, never a silent local fallback.

### 5.4 Policy vocabulary

Replace the current `local`, `container`, `readonly` set with:

- `local` - development only; no isolation; clearly labelled unsafe;
- `container` - Podman/Docker OCI sandbox (the recommended default for teams);
- `vm` - Apple `container` or Kata/gVisor where available; stronger boundary;
- remove `readonly` until a real read-only mount is implemented.

## 6. Platform matrix

| Host | Recommended | Notes |
|---|---|---|
| Linux | Rootless Podman per lane; bwrap as the no-daemon fast path | Native, no VM. Podman uses user namespaces; `bwrap` needs unprivileged user namespaces enabled (some distributions restrict them). |
| macOS Apple silicon, macOS 26+ | Podman machine for the shared VM; Apple `container` where per-container VM isolation is wanted | Podman machine uses Virtualization.framework; Apple `container` is one VM per container and macOS 26/Apple silicon only. |
| macOS older or Intel | Podman machine, or Docker Desktop if already licensed | No Apple `container`; VM sharing is the practical path. |
| Windows 11 | Podman machine on WSL2, or Docker Desktop if already licensed | WSL2 is the shared Linux VM; Windows Sandbox is Pro/Enterprise, one instance, and not per-agent automation. AppContainer is process-level and needs substantial Win32 work. |
| Windows Server/CI | A Linux CI runner with Podman/Kata is the practical answer | Client isolation on Windows is not the strong tier. |

Bind-mount I/O on macOS/Windows crosses the VM boundary and is slower than
Linux. For large builds, run the heavy test matrix on a Linux CI runner and keep
the local sandbox for edit/test loops.

## 7. Security truth

Containers isolate namespaces, mounts, PIDs, networks and capabilities; they do
not provide a separate kernel. A kernel or runtime escape, a misconfigured
mount, or a leaked socket can break out. For prompt-injected but not actively
hostile code, a hardened rootless container is a large improvement over the
current host process. For **actively hostile multi-tenant code**, the boundary
must be a microVM (Kata, Firecracker, gVisor) or a dedicated VM; those are
Linux/KVM technologies, so macOS/Windows clients cannot offer the same tier
locally. State that in the docs rather than calling a container "fully
isolated".

The existing `readonly` mode is not a security boundary; it should be removed or
renamed before anyone relies on it.

## 8. Live validation (2026-12-04)

Host: NixOS Linux x86_64, rootless Podman 5.7.0, bubblewrap 0.11.0 and Docker CLI
29.5.3 with no running daemon. Image: `docker.io/library/python:3.12-slim`
(digest `d497f3e5689c`).

| Check | Podman | bubblewrap |
|---|---|---|
| Mounts | only worktree `/workspace`, state `/state` | same |
| Host project root | absent | absent |
| Root filesystem | `--read-only` | tmpfs root remounted read-only |
| Environment | host secret absent; fixed `HOME`/`TMPDIR`/`PATH`/`TEAMWORK_SANDBOX` | same |
| Network | `--network=none`, connection failed | `--unshare-all`, no network |
| Identity | host uid/gid via `--userns=keep-id` | host uid/gid |
| Resources | `cpu.max=200000 100000`, `memory.max=2147483648`, `pids.max=512` | host cgroups |
| Capabilities | `CapEff=0000000000000000` | not applicable |
| Exit code | command `exit 42` returned `42` | `0` |

Docker was reported unavailable with the daemon reason and was not selected.
Reproduce with `TEAMWORK_LIVE=1 pytest tests/integration/test_sandbox_flow.py`
after pulling the image. The run proves namespace and cgroup isolation on this
host; it does not prove a kernel boundary, so the microVM tier stays the answer
for hostile code.

## 9. Migration plan

| Phase | Deliverable | Verification |
|---|---|---|
| 1 | `SandboxBackend` probe and `teamwork sandbox probe`; Podman/Docker detection; fail-closed policy | Unit tests for argv and missing runtime; `doctor` reports backend |
| 2 | Per-lane container lifecycle; mount only the task worktree and lane state; resource limits; stop/rm. Contract frozen at [Architecture 24.8](../Architecture.md#248-per-lane-sandbox-session-contract-frozen-for-phase-2) | Integration with Podman on Linux; attempts to write to `/etc`, `/` or `/home` fail while `/workspace`, `/state`, `/tmp` and `/run` stay writable; signal/process tests; fail-closed test with no ready backend |
| 3 | Tool-command execution inside the container while the agent host stays outside. Contract frozen at [Architecture 24.9](../Architecture.md#249-phase-3-tool-command-and-exec-hardening-contract-frozen) | Exec env allowlist and denied-name tests; live rootless Podman: host sentinel absent, `--env SAFE=value` present, network none, `sleep 300` timeout removes the container and leaves no process, the host-only exec lock cannot be unlinked from inside, stop/reap leaves no container |
| 4 | Agent-in-container with a host control-plane socket and a model proxy | A lane completes a task, returns a commit, and cannot read `.pi` or the ledger |
| 5 | Optional backends: bwrap (Linux), Apple `container` (macOS 26), Kata/gVisor tier | Per-OS CI jobs or documented skip with a named reason |
| 6 | Default for enterprise profiles; keep `local` for a single developer | `teamwork doctor` and `loop` fail closed when the requested backend is unavailable |

Phase 1 landed in T-0070 through T-0074, including live Podman and bubblewrap
validation. Phase 2 is merged: its contract is frozen at
[Architecture 24.8](../Architecture.md#248-per-lane-sandbox-session-contract-frozen-for-phase-2)
(T-0005), and a container-mode lane creates, uses and removes one container per
task. Phase 3's contract is frozen at
[Architecture 24.9](../Architecture.md#249-phase-3-tool-command-and-exec-hardening-contract-frozen)
(T-0006): repository and tool commands run inside that container through
`teamwork sandbox exec`, while the lane wrapper and the agent host stay outside.
Phase 4 is the one that runs the agent inside and adds the model proxy, and it
is the larger design.

## 10. Rejected alternatives

- **Docker Desktop as the required runtime** - heavy, a daemon, and a paid
  licence for large organisations. Keep it only as a detected fallback.
- **One VM per agent** - the strongest local boundary but not lightweight; the
  shared Podman machine plus per-agent containers is the balance.
- **bubblewrap as the cross-platform answer** - Linux only.
- **Apple `container` as the cross-platform answer** - macOS 26/Apple silicon
  only.
- **Windows Sandbox** - Pro/Enterprise, one instance, interactive; not a lane
  runtime.
- **WebAssembly** - cannot run arbitrary native toolchains and git.
- **`sandbox-exec` on macOS** - deprecated and not a portable contract.
- **Calling containers a hard security boundary** - false; use a microVM when
  the threat model is hostile code.

## 11. Sources

- [Podman machine init](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html) - accessed 2026-12-04
- [Podman Desktop: rootless, daemonless](https://podman-desktop.io/blog/networks-pods-kube-play-going-rootless) - accessed 2026-12-04
- [Docker Subscription Service Agreement](https://www.docker.com/legal/docker-subscription-service-agreement/) - accessed 2026-12-04
- [apple/container](https://github.com/apple/container) - accessed 2026-12-04
- [bubblewrap](https://github.com/containers/bubblewrap) - accessed 2026-12-04
- [Windows Sandbox](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/) - accessed 2026-12-04
- [AppContainer isolation](https://learn.microsoft.com/en-us/windows/win32/secauthz/appcontainer-isolation) - accessed 2026-12-04
- [gVisor](https://gvisor.dev/docs/) - accessed 2026-12-04
- [Kata Containers](https://katacontainers.io/) - accessed 2026-12-04
- [Firecracker](https://firecracker-microvm.github.io/) - accessed 2026-12-04
- [Lima](https://lima-vm.io/) - accessed 2026-12-04
