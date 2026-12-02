# Container deployment on Linux, macOS and Windows

Owner: Technical Writer.

Related: [Installation](install.md) · [Enterprise runbook](enterprise.md) · [Configuration](configuration.md) · [CLI reference](cli.md) · [Home](../index.md)

There are two supported paths to the same engine. Pick the one that matches
what is already on the host:

| Path | Needs on the host | Best when |
|---|---|---|
| **OCI image** | Docker Engine/Desktop, or Podman | You want an immutable, versioned artifact and standard container tooling. |
| **Zero-install bootstrap** | Only the Python interpreter the product already requires | You want no extra software, and teamwork generates its own service definition. |

Both paths ship the full engine: `SKILL.md`, `roles/`, `references/`,
`templates/`, `scripts/privacy_scan.py` and `git` in the image. Nothing is
published from a developer push; the GHCR workflow runs only on `v*` tags.

## Path A: the OCI image

The image is multi-arch (`linux/amd64` and `linux/arm64`), so Intel, Apple
Silicon and Windows on ARM all pull the manifest that matches them. On Windows
and macOS it is a **Linux container** run by Docker Desktop or Podman Desktop.

```console
$ export TEAMWORK_IMAGE=ghcr.io/nidvue/teamwork:latest
$ export TEAMWORK_WEBHOOK_KEY="$(python -c 'import secrets; print(secrets.token_hex(32))')"
$ docker compose up --detach        # or: podman compose up --detach
$ curl http://127.0.0.1:8765/healthz
```

If the registry is unavailable, build the same image from source:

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

The control plane binds `127.0.0.1:8765` inside the container and publishes the
same port on the host. State lives in the named volume `teamwork-pi`; the signed
key comes from `TEAMWORK_WEBHOOK_KEY` and is never baked into the image.

## Path B: zero-install bootstrap

Use the engine you already have (a skill clone or an installed package). The
`deploy` command writes files only; it never starts a service, installs a
package or contacts a network.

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
