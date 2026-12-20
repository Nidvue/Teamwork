# Container deployment on Linux, macOS and Windows

Owner: Technical Writer.

Related: [Installation](install.md) · [Enterprise runbook](enterprise.md) · [Kubernetes deployment](kubernetes.md) · [Configuration](configuration.md) · [CLI reference](cli.md) · [Home](../index.md)

There are three supported paths to the same engine. Pick the one that matches
what is already on the host:

| Path | Needs on the host | Best when |
|---|---|---|
| **OCI image** | Docker Engine/Desktop, or Podman | You want an immutable, versioned artifact and standard container tooling. |
| **Kubernetes and Helm** | Cluster with `kubectl` or `helm` | You run HA replicas with Postgres, Redis, `NetworkPolicy` and Ingress ([Kubernetes deployment](kubernetes.md)). |
| **Zero-install bootstrap** | Only the Python interpreter the product already requires | You want no extra software, and teamwork generates its own service definition. |

Both `Dockerfile` (control plane) and `Dockerfile.agent` (isolated lane image)
run as non-root `USER tw` (UID/GID `10001`), ship the full engine (`SKILL.md`,
`roles/`, `references/`, `templates/`, `scripts/privacy_scan.py` and `git`), and
pin base images by digest. `Dockerfile.agent` installs `opencode-ai@1.19.6` with
`npm install -g --no-fund --no-audit` and copies only the self-contained binary.
Nothing is published from a developer push; the GHCR workflow runs only on `v*`
tags.

## Path A: the OCI image

The image is multi-arch (`linux/amd64` and `linux/arm64`), so Intel, Apple
Silicon and Windows on ARM all pull the manifest that matches them. On Windows
and macOS it is a **Linux container** run by Docker Desktop or Podman Desktop.

`docker-compose.yml` uses `${TEAMWORK_IMAGE:-teamwork-agents:local}` so a local
build works out of the box and released environments can pin a GHCR tag:

```console
$ export TEAMWORK_WEBHOOK_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
$ docker compose up --detach        # uses ${TEAMWORK_IMAGE:-teamwork-agents:local}
$ curl http://127.0.0.1:8765/healthz
```

To pull the published release image instead, export `TEAMWORK_IMAGE=ghcr.io/nidvue/teamwork:latest` before starting Compose. If building from source:

```console
$ git clone --depth 1 https://github.com/Nidvue/Teamwork.git
$ cd Teamwork && docker build --tag teamwork-agents:local .
$ TEAMWORK_IMAGE=teamwork-agents:local docker compose up --detach
```

### Host conventions

| Host | Project repo to mount | Notes |
|---|---|---|
| Linux | `TEAMWORK_PROJECT_REPO=$PWD` | Default `.` works when you run compose from the project root. |
| macOS | `TEAMWORK_PROJECT_REPO="$PWD"` | Docker Desktop and Podman Desktop need the directory shared in their settings. |
| Windows (PowerShell) | `$env:TEAMWORK_PROJECT_REPO = (Get-Location).Path` | Compose accepts a Windows path; keep the leading drive letter. |

Inside the container, `Dockerfile` binds `0.0.0.0:8765` (`--host 0.0.0.0 --port 8765`)
so container port forwarding works across the bridge, while `docker-compose.yml`
publishes `"127.0.0.1:8765:8765"` so only the host loopback interface is exposed.
State lives in the named volume `teamwork-pi`, `read_only: true` pairs with
`tmpfs` mounts at `/tmp`, `/var/tmp` and `/home/tw` (`rw,noexec,nosuid,size=64m`),
and the signing key comes from `TEAMWORK_WEBHOOK_KEY` (never baked into the
image). `Dockerfile` `HEALTHCHECK` probes `GET http://127.0.0.1:8765/healthz`
and runs `teamwork health --skip-git-check`. Compose sets
`TEAMWORK_SKIP_GIT_CHECK=1`, `cap_drop: [ALL]`, `no-new-privileges:true`,
`mem_limit: 512m`, `cpus: 1.0`, `pids_limit: 256`, and probes
`http://127.0.0.1:8765/healthz` via `urllib.request.urlopen` (without calling
`teamwork health --skip-git-check`).

## Path B: zero-install bootstrap

Use the engine you already have (a skill clone or an installed package). The
`deploy` command writes files only; it never starts a service, installs a
package or contacts a network. For Kubernetes manifests (`deploy k8s`) or Helm
charts (`deploy helm`), see [Kubernetes deployment](kubernetes.md).

```console
$ python scripts/teamwork.py deploy plan --deploy-system Linux
$ python scripts/teamwork.py deploy apply --deploy-system Linux
```

| Target | Generated file | Apply it with |
|---|---|---|
| Linux | `~/.config/systemd/user/teamwork-<team>.service` | `systemctl --user enable --now teamwork-<team>` |
| macOS | `~/Library/LaunchAgents/com.nidvue.teamwork-<team>.plist` | `launchctl load <plist>` |
| Windows | `<LOCALAPPDATA>\Teamwork\<team>\install.ps1` | `powershell -File install.ps1` |

`plan` prints the whole plan as JSON and writes nothing. `apply` creates a
0600 signing key, a 0600 env file and the native service definition. `status`
reports which files exist. Use `--home PATH` to generate files for another
account and `--port` to change the bind port.

## Maintenance

| Task | OCI path | Zero-install path |
|---|---|---|
| Health | `curl /healthz`, `curl /readyz` | `teamwork health --json` |
| Config check | `docker compose exec teamwork teamwork config check --json` | `teamwork config check --json` |
| Doctor | `docker compose exec teamwork teamwork doctor --json` | `teamwork doctor --json` |
| Upgrade | `docker compose pull && docker compose up --detach` | regenerate with `deploy apply`, then restart the service |
| Rollback | set `TEAMWORK_IMAGE` to the previous tag and re-run compose | restore the previous service definition and env file |
| Backup | `docker compose down`, copy the `teamwork-pi` volume, `up` | copy the generated data directory |
| Restore | reverse the backup after stopping the stack | copy the directory back and apply the key with mode 0600 |

Secrets are masked as `<set>` in every doctor/config report. Never commit a
key file or an env file.

## What is proven where

Docker is not installed on the development host. Image properties (digest pin,
git, full bundle, probe definitions) are asserted by local unit tests; the real
multi-arch build, hadolint, Trivy HIGH/CRITICAL scan and compose smoke run in
CI. The zero-install manifests are generated and asserted locally for all three
targets, but starting a service is an operator action and is never executed by
the test suite.
