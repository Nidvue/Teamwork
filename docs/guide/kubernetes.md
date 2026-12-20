# Kubernetes deployment - Nidvue Teamwork

Owner: Release Engineer.

Related: [Home](../index.md) · [Enterprise runbook](enterprise.md) · [Container deployment](container.md) · [Configuration](configuration.md) · [CLI reference](cli.md) · [Architecture](architecture.md)

This reference covers production Kubernetes and Helm deployment of the Nidvue
Teamwork control plane, multi-replica Postgres and Redis coordination backends,
capability tokens, cryptographic ledger signing, observability, FinOps guards,
and disaster recovery. For local single-host Compose and zero-install service
units, see [Container deployment](container.md) and the
[Enterprise runbook](enterprise.md).

## 1. Deployment generators and pod hardening

Generate raw Kubernetes manifests or a Helm chart from the CLI:

```console
$ teamwork deploy k8s [--name NAME] [--storage-size SIZE] [--replicas N] [--json]
$ teamwork deploy helm [--name NAME] [--storage-size SIZE] [--replicas N] [--json]
```

Both generators default to `DEFAULT_K8S_REPLICAS = 1` with `strategy.type: Recreate`
(switching to `RollingUpdate` when `replicas > 1`), invoke `command: ["teamwork"]`
with `args: ["serve", "--host", "0.0.0.0", "--port", ..., "--signing-key-env", "TEAMWORK_WEBHOOK_KEY"]`,
and apply a hardened pod and container `SecurityContext`:

| Setting | Value | Purpose |
|---|---|---|
| `runAsNonRoot` | `true` | refuses root UID containers |
| `runAsUser` / `runAsGroup` / `fsGroup` | `10001` | fixed unprivileged UID and GID |
| `readOnlyRootFilesystem` | `true` | blocks writes outside mounted volumes |
| `allowPrivilegeEscalation` | `false` | blocks setuid binaries and capability elevation |
| `seccompProfile.type` | `RuntimeDefault` | applies the container runtime default seccomp filter |
| `capabilities.drop` | `["ALL"]` | drops all Linux capabilities (`cap_drop: ALL`) |

Because `readOnlyRootFilesystem` is `true`, both generators mount an `emptyDir`
at `/tmp` (`64Mi`), an `emptyDir` at `/home/tw` (`16Mi`), and a
PersistentVolumeClaim at `/srv/teamwork/.pi` (`ReadWriteOnce` for `replicas=1`;
switch to `ReadWriteMany` when `replicas > 1` or share state via `PostgresStore`
and `RedisLockBackend`). Add a dedicated writable mount
when `--db` uses a local SQLite file. Keep every secret (`TEAMWORK_WEBHOOK_KEY`,
`TEAMWORK_CAPABILITY_SECRET`, `TEAMWORK_CONTROLPLANE_TOKEN`, ledger HMAC keys,
and backend DSNs) in a Kubernetes `Secret` injected through environment
variables, never in a `ConfigMap` or container image layer. Both generators
inject `TEAMWORK_WEBHOOK_KEY` as required and `TEAMWORK_CONTROLPLANE_TOKEN`
from `secretKeyRef` with `optional: true`.

In Helm, `templates/secret.yaml` renders a `Secret` only when
`secret.create: true` (default `false`; set `secret.webhookKey` and optional
`secret.controlplaneToken`, or supply `secret.existingSecret`). The Helm
Deployment image template supports digest pins: if `image.tag` starts with `@`
(such as `@sha256:...`), it renders `repository` + `tag` directly instead of
adding a colon separator.

Install optional backend dependencies when building custom images or local
environments:

<!-- release-consistency: channel-unavailable -->
```console
$ python -m pip install "teamwork-agents[postgres,redis]"
$ python -m pip install "teamwork-agents[enterprise]"
```

## 2. Probes, graceful drain, NetworkPolicy, PDB, and Ingress

### Liveness and readiness probes

| Endpoint | Cache TTL | Healthy response | Unhealthy or stopping response |
|---|---|---|---|
| `GET /healthz` | uncached | `200` `{"status":"ok"}` | `503` `{"error":"stopping"}` during shutdown |
| `GET /readyz` | `5.0` seconds (`READYZ_CACHE_SECONDS`) | `200` `{"ready":true,"status":"ok"}` | `503` `{"ready":false,"status":"degraded"\|"fail"}` or `{"error":"stopping"}` |

- Point `livenessProbe` at `/healthz` so transient git, store, or policy issues
  do not cause a crash loop.
- Point `readinessProbe` at `/readyz` so traffic drains whenever any dependency
  check (`git`, `policy`, `store`, `ledger`) degrades or fails. `/readyz` runs
  one single-flight health probe outside the cache lock when the cache expires.
- Sending `SIGTERM` or `SIGINT` flips the server into `stopping` state via a
  pre-spawned shutdown watcher thread. All probe, metrics, and webhook routes
  immediately return `503` `{"error":"stopping"}` while active handlers finish
  within `SHUTDOWN_TIMEOUT` (`5.0` seconds).
- The generated manifests set `terminationGracePeriodSeconds: 30` and a
  `preStop` hook executing `["/bin/sh", "-c", "sleep 5"]`. Raise the sleep past
  `READYZ_CACHE_SECONDS` (`5.0` s) if your Ingress takes longer to remove
  terminated endpoints.

### PodDisruptionBudget and NetworkPolicy

- Configure a `PodDisruptionBudget` (`minAvailable: 1` or `maxUnavailable: 1`)
  when running two or more control-plane replicas backed by Postgres and Redis.
- The generated `NetworkPolicy` allows ingress on the service port and default
  egress on `53/UDP`, `53/TCP`, and `443/TCP`. Pass `extra_egress_ports` (or
  Helm `networkPolicy.extraEgressPorts`) to open backend TCP ports:

| Direction | Peer | Port / Protocol | Purpose |
|---|---|---|---|
| Ingress | Ingress controller | `8765/TCP` | HTTPS-terminated webhook traffic |
| Ingress | Prometheus scraper | `8765/TCP` | `GET /metrics` scraping |
| Egress | CoreDNS / cluster DNS | `53/UDP`, `53/TCP` | service name resolution |
| Egress | HTTPS endpoints | `443/TCP` | outbound TLS traffic |
| Egress | PostgreSQL service (`extraEgressPorts`) | `5432/TCP` | `PostgresStore` state persistence |
| Egress | Redis service (`extraEgressPorts`) | `6379/TCP` | `RedisLockBackend` distributed leases |
| Egress | OTLP collector (`extraEgressPorts`) | `4317/TCP` or `4318/TCP` | metric export from CLI jobs |

### TLS Ingress, bearer auth, and trusted proxies

Terminate TLS at the Kubernetes `Ingress` controller; `teamwork serve` speaks
plain HTTP behind the proxy. Both `render_k8s` and `render_helm` emit an
`Ingress` routing only `path: /webhook` with `pathType: Exact` so `/readyz` and
`/metrics` stay off the public Ingress. Whenever the control plane is reachable
through an Ingress or service mesh, configure both variables below:

| Variable | Meaning |
|---|---|
| `TEAMWORK_CONTROLPLANE_TOKEN` | Bearer token required on `/readyz` and `/metrics` (optional secretKeyRef) |
| `TEAMWORK_READYZ_UNAUTHENTICATED` | set to `1` to leave `/readyz` unauthenticated for Kubernetes probes while keeping `/metrics` Bearer-protected |
| `TEAMWORK_TRUSTED_PROXIES` | Comma-separated proxy IPs or CIDRs allowed to supply `X-Forwarded-For` |

Set `TEAMWORK_TRUSTED_PROXIES` strictly to your Ingress or load-balancer CIDRs
so external callers cannot spoof client IPs to bypass the control-plane rate
limiter (`429 {"error":"rate_limited"}`). Rate-limit buckets and in-memory
`/metrics` counters (`teamwork_requests_total`, `teamwork_in_flight`,
`teamwork_webhooks_total`) are per-pod when running multiple replicas. Keep
`X-Teamwork-Signature` HMAC verification active on `POST /webhook` in addition
to TLS and bearer checks. Set `TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP=1` to require
`X-Teamwork-Timestamp` replay protection on every webhook request. For direct
`/readyz` checks when `TEAMWORK_CONTROLPLANE_TOKEN` is set (and
`TEAMWORK_READYZ_UNAUTHENTICATED` is unset), pass
`-H "Authorization: Bearer $TEAMWORK_CONTROLPLANE_TOKEN"`.

## 3. HA coordination backends and monotonic fencing

### Local CLI scope vs HA adapters

The default `teamwork` CLI operates locally on a single host using markdown
role queues, `SQLiteStore` (WAL journal managed by `teamwork db`), and
host-level advisory file locks (`fcntl` on POSIX, `msvcrt` on Windows). When
scaling the control plane across multiple Kubernetes pods, use the two HA
protocol adapters instead:

| Interface | Local default | HA backend | Configuration |
|---|---|---|---|
| `StorageBackend` | `SQLiteStore` | `PostgresStore` (`psycopg >= 3`) | `TEAMWORK_POSTGRES_DSN` |
| `LockBackend` | POSIX/Windows host lock | `RedisLockBackend` (`redis >= 5`) | `TEAMWORK_REDIS_URL` |

### Monotonic fencing semantics

Distributed locks expire under GC pauses or network partitions. To stop a
stalled pod from overwriting newer state after losing its lease:

1. `RedisLockBackend` issues a monotonically increasing fencing token (`fence`)
   with each lock acquisition.
2. Any write path gated by that lock passes the fencing token alongside the
   mutation.
3. The backend compares the incoming fencing token against the highest seen
   token for that resource and rejects stale writers whose token trails the
   current epoch.

Never clear an active Redis lease manually during live traffic; wait for lease
expiry or verify the holder pod has terminated first.

## 4. Capability tokens and cryptographic ledger signing

### RBAC capability tokens (`ROLE_SCOPES`)

Issue and verify HMAC-SHA256 tokens bound to each role's allowed scopes in
`ROLE_SCOPES` across all 16 roles (`ceo`, `cto`, `coo`, `cfo`, `architect`,
`team-leader`, `product-manager`, `project-manager`, `designer`, `developer`,
`tester`, `reviewer`, `security-auditor`, `release-engineer`,
`technical-writer`, `data-engineer`):

```console
$ export TEAMWORK_CAPABILITY_SECRET='<secret-from-k8s-secret>'
$ export TEAMWORK_ENFORCE_CAPABILITIES=1
$ teamwork capability issue --secret-env TEAMWORK_CAPABILITY_SECRET --subject reviewer-1 --scope review:verdict
$ teamwork capability verify --token <issued-token> --secret-env TEAMWORK_CAPABILITY_SECRET --scope review:verdict
$ teamwork capability verify --token-env TEAMWORK_CAPABILITY_TOKEN --secret-env TEAMWORK_CAPABILITY_SECRET --scope review:verdict
```

- Pass exactly one of `--token` or `--token-env` to `capability verify`.
- Tokens are signed with `--secret-env` (default `TEAMWORK_CAPABILITY_SECRET`;
  `TEAMWORK_CAPABILITY_KEY` is deprecated and flagged by `teamwork config check`).
- Setting `TEAMWORK_ENFORCE_CAPABILITIES=1` enables capability enforcement on
  role-scoped operations.

### Cryptographic HMAC ledger signing and key rotation

Enable mandatory ledger signatures in `policy.toml` and supply the key variable
name through `TEAMWORK_LEDGER_KEY_ENV`:

```toml
[security]
require_signed_ledger = true
```

```console
$ export TEAMWORK_LEDGER_KEY_ENV=TW_LEDGER_HMAC_KEY
$ export TW_LEDGER_HMAC_KEY='<current-hmac-secret>'
$ teamwork ledger verify
```

Rotate keys without breaking the hash chain or signature sidecar using
`teamwork ledger resign`:

```console
$ export TW_LEDGER_HMAC_KEY_OLD="$TW_LEDGER_HMAC_KEY"
$ export TW_LEDGER_HMAC_KEY='<new-hmac-secret>'
$ teamwork ledger resign --old-key-env TW_LEDGER_HMAC_KEY_OLD --by release-engineer
$ teamwork ledger verify
```

`ledger resign` verifies prior signatures against `--old-key-env`, re-signs
entries under the key named by `TEAMWORK_LEDGER_KEY_ENV`, updates the sidecar,
and appends a `ledger.resign` event to `Ledger.jsonl`. Remove the old key from
the Secret once verification passes.

## 5. MCP stdio server, observability, SARIF, and FinOps

### MCP stdio server (`teamwork mcp serve`)

Run `teamwork [--project PATH] [--team NAME] mcp serve` as a scoped sidecar or
local agent-host subprocess:

- Reads JSON-RPC 2.0 requests on stdin and supports both `Content-Length`
  framed headers and newline-delimited JSON (NDJSON) messages.
- Processes JSON-RPC notifications (messages without an `id`, such as
  `notifications/initialized`) without returning an error response.
- Exposes read-only inspection tools (`team_board`, `task_list`,
  `criteria_list`, `health_check`) over the project workspace without opening a
  listening TCP socket.

### Prometheus, OTLP export, SARIF import, and FinOps `costguard`

- **Control-plane metrics (`GET /metrics`):** scraped by Prometheus; reports
  in-memory HTTP and webhook counters (`teamwork_requests_total`,
  `teamwork_in_flight`, `teamwork_webhooks_total`).
- **Workspace metrics (`teamwork metrics`):** run in a CronJob or CLI step to
  export workspace gauges and counters (`teamwork_open_tasks`,
  `teamwork_review_queue_unclaimed`, `teamwork_reviewer_lanes`,
  `teamwork_ledger_records_total`, `teamwork_lane_packet_bytes`,
  `teamwork_lane_tokens_total`) via `--format otlp --export --endpoint URL`.
- **SARIF ingestion:** `teamwork sarif import --file <scan.sarif> --json`
  parses SARIF 2.1.0 security output and maps changed paths to owner roles
  using `scan_route`.
- **FinOps `costguard` and SLO gates:** `costguard` enforces
  `budget.max_tokens_per_task` and `budget.max_usd_per_milestone` from
  `policy.toml` (with `budget.hard_stop = true` refusing over-budget runs), and
  `teamwork slo evaluate --json` exits `2` on any high-severity SLO breach and
  `0` otherwise.

## 6. Disaster recovery, upgrade, and rollback runbook

### Pre-upgrade backup checklist

1. Freeze automated dispatches and drain active lanes cleanly.
2. Verify the hash-chained ledger and export an audit bundle:

```console
$ teamwork ledger verify
$ teamwork ledger export --by release-engineer
```

3. Snapshot backing state:
   - PostgreSQL (`PostgresStore`): run `pg_dump --format=custom` to an
     off-cluster backup bucket and record the dump checksum.
   - Local SQLite (`SQLiteStore`): checkpoint WAL and verify the backup image:

```console
$ teamwork db --path ./state/teamwork.db backup --dest ./backups/pre-upgrade.db
$ teamwork db --path ./backups/pre-upgrade.db verify
```

4. Archive `Ledger.jsonl`, its HMAC signature sidecar, and `Settings.json`.

### Rolling upgrade procedure

1. Confirm image digest provenance and check configuration before deploying:

```console
$ gh attestation verify oci://ghcr.io/nidvue/teamwork:<tag> --repo Nidvue/Teamwork
$ teamwork config check --json
$ teamwork health --json --skip-git-check
```

2. Apply the updated Helm release or Kubernetes manifests:

```console
$ helm upgrade teamwork <chart-dir> --set image.tag=<new-tag> --wait
$ kubectl rollout status deployment/teamwork --timeout=120s
```

3. If using a local SQLite database file, run `teamwork db --path ./state/teamwork.db migrate`.
4. Confirm `/readyz` returns HTTP `200`, `teamwork ledger verify` exits `0`,
   and `GET /metrics` increments cleanly.

### Rollback procedure

If `/readyz` stays `503` or post-upgrade checks fail:

1. Roll back the Helm release or Deployment to the previous immutable image tag:

```console
$ helm rollback teamwork
$ kubectl rollout status deployment/teamwork --timeout=120s
```

2. Restore pre-upgrade state if schema or records changed:
   - PostgreSQL: restore the pre-upgrade `pg_dump` snapshot into a clean
     database and point `TEAMWORK_POSTGRES_DSN` at it.
   - SQLite: restore and re-verify the pre-upgrade backup:

```console
$ teamwork db --path ./state/teamwork.db restore --src ./backups/pre-upgrade.db --force
$ teamwork db --path ./state/teamwork.db verify
```

3. Run `teamwork ledger verify`, `teamwork health --json --skip-git-check`, and
   `curl -fsS -H "Authorization: Bearer $TEAMWORK_CONTROLPLANE_TOKEN" http://127.0.0.1:8765/readyz`
   (omit the header only when `TEAMWORK_CONTROLPLANE_TOKEN` is unset or
   `TEAMWORK_READYZ_UNAUTHENTICATED=1`) before resuming dispatches.
