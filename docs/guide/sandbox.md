# Sandboxed execution

Owner: Architect.

Related: [CLI reference](cli.md)

## 1. What this is

A task keeps its git worktree. The sandbox is the execution boundary around that
worktree: the commands see only the task tree and a per-lane state directory, not
the project root, `.pi`, `HOME`, SSH keys or the container socket.

The host `teamwork` engine remains the control plane. The sandbox is the data
plane. Containers isolate mount, PID, network and user namespaces; they share the
host kernel and are **not** a hard security boundary for actively hostile code.

## 2. Per-platform choice

`teamwork sandbox probe` reports the selected backend and every alternative on
the host. `auto` uses this order:

| Host | Preference | Notes |
|---|---|---|
| Linux | Podman, bubblewrap, Docker | Podman is rootless and daemonless; bwrap is the no-daemon fast path with the host toolchain; Docker is a compatible fallback |
| macOS 26 Apple silicon | Apple `container`, Podman, Docker | Apple `container` is one lightweight VM per container; Podman machine is one shared VM and works on older macOS/Intel |
| Windows | Podman (WSL2), Docker | One shared Linux VM; Windows Sandbox is Pro/Enterprise, one instance and interactive |

A requested backend that is unavailable is an error. `sandbox run` never falls
back to a local process silently.

## 3. Commands

```console
$ teamwork sandbox probe [--backend auto|podman|docker|bwrap|apple-container] [--json]
$ teamwork sandbox run [--backend NAME] [--worktree PATH] [--state PATH] [--image IMAGE] \
    [--network none|bridge] [--memory 2g] [--cpus 2] [--pids 512] [--allow-env NAME] \
    [--dry-run] -- CMD...
$ teamwork sandbox bootstrap [--backend NAME] [--offline PATH] [--vm-image PATH] [--dry-run | --yes] [--json]
```

`probe` reads the version and asks each OCI runtime for readiness (`podman info`,
`docker info`); a CLI with a stopped daemon or machine is reported unavailable
with the reason. It starts no container. `run --dry-run` prints the exact argv
and starts nothing. `run` returns the command's exit code.

`bootstrap` is a dry run by default. `--yes` is the explicit consent that
executes the printed commands. `init` never installs a runtime.

## 4. What the plan enforces

The OCI plan:

- mounts only `<task worktree>:/workspace` and `<lane state>:/state`;
- does not mount the project root, `.pi`, `HOME`, SSH or the runtime socket;
- `--read-only` root, `--tmpfs /tmp`, `--tmpfs /run`;
- `--cap-drop=ALL`, `--security-opt=no-new-privileges`;
- `--pids-limit`, `--memory`, `--cpus`;
- `--network=none` by default;
- a fixed in-container `PATH`, `HOME=/state/home` and `TMPDIR=/tmp`;
- only the fixed variables above and names passed with `--allow-env NAME` are
  forwarded; a provider token is not passed by default.

Podman adds `--userns=keep-id`; Docker adds `--init` and an explicit user.
Apple `container` adds a VM boundary.

The bubblewrap plan uses `--unshare-all`, `--die-with-parent`, `--clearenv`, a
read-only host toolchain bind, a private tmpfs root remounted read-only and only
the worktree/state writable binds. It binds `/usr`, `/bin`, `/lib`, `/lib64`,
`/sbin`, `/nix/store`, `/nix/var/nix/profiles/default`, `/run/current-system/sw`
and `/run/wrappers` when they exist, and sets a `PATH` that resolves inside the
jail. It is Linux-only and does not provide a reproducible image.

## 5. Images

The default image is `docker.io/library/python:3.12-slim` only for a smoke run;
the fully qualified name avoids Podman short-name resolution. A real project
should use its own dev image with the toolchain the project needs, pinned by
digest:

```console
$ teamwork sandbox run --image ghcr.io/acme/dev@sha256:<digest> -- make test
```

Do not use `:latest` in an enterprise lane. Build the project image in CI or use
a digest-pinned base; the sandbox does not build images.

## 6. Bootstrap

| Host | Install path |
|---|---|
| Linux | The available package manager (`apt-get`, `dnf`, `pacman`, `apk`, `zypper`) with `sudo -n` |
| macOS | `brew install podman`, then `podman machine init` and `podman machine start`; Apple `container` from Apple's signed package |
| Windows | `winget install RedHat.Podman`, then `podman machine init` and `start` on WSL2 |
| NixOS | `virtualisation.podman = true;` in `configuration.nix` provides `policy.json` and `registries.conf` before the first pull |
| Offline | `--offline <installer>`; `--vm-image <path>` for a local machine image |

The first `podman machine start` downloads the VM image. The machine is shared
by all lanes; a container is created per task. `--yes` does not raise privileges;
a command that needs an interactive sudo prompt fails and prints the exact
command for the operator to run.

## 7. Security boundary

| Backend | Boundary | Suitable for |
|---|---|---|
| Podman/Docker | namespaces, mounts, caps, cgroups | semi-trusted agent commands and prompt-injected code |
| bubblewrap | namespaces, no daemon | Linux, trusted host toolchain |
| Apple `container` | one lightweight VM per container | macOS 26 Apple silicon, stronger local boundary |
| Kata/gVisor/Firecracker | microVM or user-space kernel | actively hostile multi-tenant code on Linux |

A kernel or runtime escape is outside the container boundary. Use the microVM
tier when the threat model is hostile code; the macOS/Windows client backends
cannot provide that same tier locally.

## 8. Current implementation

This is the Phase 1 implementation: probe, per-platform selection, hardened
plan, one-command run and explicit bootstrap. A long-lived per-lane container
lifecycle and an agent-inside-container control-plane socket are the next
phases.

Live validation on NixOS Linux x86_64 with rootless Podman 5.7.0, bubblewrap
0.11.0 and Docker CLI 29.5.3 measured: only `/workspace` and `/state` mounted,
host project root absent, root read-only, no unlisted environment variable,
`--network=none`, zero effective capabilities, `cpu.max=200000 100000`,
`memory.max=2147483648`, `pids.max=512`, and the command exit code returned.
Docker was reported unavailable because its daemon was not running. The live
tests run with `TEAMWORK_LIVE=1 pytest tests/integration/test_sandbox_flow.py`
and are skipped by default; they prove runtime isolation, not a kernel boundary.

## 9. References

- [Podman machine init](https://docs.podman.io/en/latest/markdown/podman-machine-init.1.html) - accessed 2026-12-04
- [Podman Desktop](https://podman-desktop.io/) - accessed 2026-12-04
- [apple/container](https://github.com/apple/container) - accessed 2026-12-04
- [bubblewrap](https://github.com/containers/bubblewrap) - accessed 2026-12-04
- [Docker subscription agreement](https://www.docker.com/legal/docker-subscription-service-agreement/) - accessed 2026-12-04
