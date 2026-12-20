# Enterprise operations - Nidvue Teamwork

Owner: Technical Writer.

Related: [Configuration](configuration.md) · [Kubernetes deployment](kubernetes.md) · [Home](../index.md) · [Installation](install.md) · [Operations](operations.md) · [CLI reference](cli.md) · [Architecture](architecture.md) · [How it works](how-it-works.md) · [Container deployment](container.md)

This is the operator runbook for the M47 enterprise surface. A deployment runs
the CLI on disk alongside an optional HTTP control plane (`teamwork serve` or
`teamwork daemon`), native service definitions or Kubernetes/Helm manifests
(`teamwork deploy`), and optional Postgres/Redis backends. All CLI commands
below are frozen in `docs/Team/Architecture.md`, section 23.5.

## 1. Production topology

| Component | Runs where | State |
|---|---|---|
| `teamwork` CLI | operator host or lane process | one process per command |
| Local daemon (`teamwork daemon`) | host background process (`--foreground` supported) | `Runtime/Daemon/<Team>.pid` and `Runtime/Daemon/Daemon.json` (`0600`: `pid`, `host`, `port`, `token`, `team`) plus on-disk workspace |
| Team workspace `.pi/Teamwork/Teams/<Team>/` | shared host or PVC | source of truth, gitignored, never committed |
| `Ledger.jsonl` | inside the team workspace | append-only, hash-chained, optional HMAC sidecar |
| Store (`SQLiteStore` / `PostgresStore`) | `--db` local SQLite or `TEAMWORK_POSTGRES_DSN` | WAL SQLite (`teamwork db`) or Postgres |
| Control plane (`teamwork serve`) | loopback or Ingress-fronted Kubernetes pod | in-memory HTTP metrics plus workspace state |

- The team makes progress from disk state without requiring a daemon, or can run
  explicitly under `teamwork daemon`, systemd/launchd/Scheduled Tasks
  (`teamwork deploy`), or Kubernetes ([Kubernetes deployment](kubernetes.md)).
- The control plane is an operator convenience, not a public API gateway.
- Bind it to `127.0.0.1` and keep it off the network edge.
- Secrets come from the environment of the `serve` process, never from a file in
  the repository; see [Configuration](configuration.md).

## 2. Start the control plane

```console
$ export TEAMWORK_WEBHOOK_KEY='<set-from-your-secret-manager>'
$ teamwork serve --host 127.0.0.1 --port 8765 \
      --signing-key-env TEAMWORK_WEBHOOK_KEY \
      --db ./state/teamwork.db
```

| Flag | Required | Meaning |
|---|---|---|
| `--host` | no | bind address; keep `127.0.0.1` in production |
| `--port` | no | listening port; the frozen example uses `8765` |
| `--signing-key-env` | yes | name of the environment variable holding the webhook signing key |
| `--db` | no | SQLite path; adds the store check to `/readyz` |

- A missing or empty signing-key variable is a startup refusal: exit `2`, no bind.
- The server runs in the foreground; `SIGINT` (Ctrl-C) stops it.
- Run it under a supervisor that restarts the process after a crash or a host
  reboot, and rotate the key in the supervisor's environment.
- Without `--db`, the store check reports the markdown backend and `/readyz`
  stays dependency-aware for git, policy and ledger.

## 3. Probe contract

| Request | Status | Body | Contract |
|---|---|---|---|
| `GET /healthz` | `200` | `{"status":"ok"}` | process-only liveness; ignores git, policy, store and ledger |
| `GET /readyz` | `200` | `{"ready":true,"status":"ok"}` | every dependency check is `ok` (cached up to `5.0` s via `READYZ_CACHE_SECONDS`) |
| `GET /readyz` | `503` | `{"ready":false,"status":"degraded"\|"fail"}` | at least one dependency check is not `ok` |
| `GET /metrics` | `200` | Prometheus text, `text/plain; version=0.0.4` | live in-memory control-plane runtime series |
| Any route while stopping | `503` | `{"error":"stopping"}` | graceful shutdown drain after `SIGTERM` or `SIGINT` |
| Protected route without valid Bearer token | `401` | `{"error":"unauthorized"}` | enforced when `TEAMWORK_CONTROLPLANE_TOKEN` is configured |
| `POST /webhook` valid | `202` | `{"accepted":true,"event_type":"..."}` | event emitted, `teamwork_webhooks_total` incremented |
| `POST /webhook` duplicate `event_id` | `202` | `{"accepted":true,"duplicate":true}` | accepted idempotently inside the replay window without re-emitting |
| `POST /webhook` rate-limited | `429` | `{"error":"rate_limited"}` | exceeded per-IP rate limit (respecting `TEAMWORK_TRUSTED_PROXIES` for `X-Forwarded-For`) |
| `POST /webhook` body over `1 MiB` | `413` | `{"error":"body_too_large"}` | payload exceeds `MAX_BODY_BYTES` |
| `POST /webhook` bad `Content-Length` | `400` | `{"error":"invalid_content_length"}` or `{"error":"multiple_content_length"}` | negative, non-integer, or duplicate `Content-Length` header |
| `POST /webhook` `Transfer-Encoding` | `501` | `{"error":"transfer_encoding_unsupported"}` | chunked or encoded transfer bodies are rejected |
| `POST /webhook` read timeout | `408` | `{"error":"request_timeout"}` | request body read exceeded deadline |
| `POST /webhook` short body | `400` | `{"error":"incomplete_body"}` | stream ended before `Content-Length` bytes |
| `POST /webhook` bad timestamp | `401` | `{"error":"invalid_timestamp"}` or `{"error":"timestamp_out_of_window"}` | `X-Teamwork-Timestamp` missing/malformed or skewed when sent or `TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP=1` |
| `POST /webhook` bad event id | `400` | `{"error":"invalid_event_id"}` | `event_id`/`id` exceeded `MAX_EVENT_ID_LENGTH` |
| `POST /webhook` no key | `401` | `{"error":"missing_signing_key"}` | signing key absent at startup |
| `POST /webhook` bad sig | `401` | `{"error":"invalid_signature"}` | signature did not verify |
| `POST /webhook` bad JSON | `400` | `{"error":"invalid_json"}` | body is not a JSON object |
| any other path | `404` | `{"error":"not_found"}` | no route |

- Liveness and readiness are deliberately different: a dirty git tree does not
  kill the process, but it does make `/readyz` answer `503`.
- `/readyz` caches its health evaluation for `5.0` seconds (`READYZ_CACHE_SECONDS`)
  with single-flight execution outside the cache lock; shutdown signals wake a
  pre-spawned watcher thread rather than spawning a thread inside the signal
  handler. See [Kubernetes deployment](kubernetes.md) for `preStop` and
  grace-period sizing.
- The webhook signature is HMAC-SHA256 over the **raw** request body (or
  `<timestamp>.<raw_body>` when `X-Teamwork-Timestamp` is supplied or
  `TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP=1`):

  ```text
  X-Teamwork-Signature: sha256=<hex digest of HMAC_SHA256(signing_key, signed_body)>
  ```

- The `sha256=` prefix is optional on the wire and the comparison is constant
  time. Senders should use the prefix.
- A JSON body may carry `event_type` and `payload`; without them the event type
  is `webhook.received` and the whole object becomes the payload.
- Accepted events are appended to `Runtime/Events.jsonl` on the team tree, so
  `EventBus.replay()` can consume them after a restart; a registered subscriber
  can still trigger SLO remediation events in the same process.

## 4. Health and readiness from the CLI

```console
$ teamwork health [--json] [--db PATH] [--org PATH] [--repo-policy PATH] [--skip-git-check]
```

| Flag | Meaning |
|---|---|
| `--json` | one machine-readable `HealthReport` object |
| `--db PATH` | check the SQLite store at `PATH` instead of the markdown backend |
| `--org PATH` | org-baseline `policy.toml` to validate |
| `--repo-policy PATH` | repo-override `policy.toml` to validate |
| `--skip-git-check` | omit the git repository cleanliness check (same effect as `TEAMWORK_SKIP_GIT_CHECK=1`) |

| Status | aggregate rule | CLI exit | `/readyz` |
|---|---|---|---|
| `ok` | every check is `ok` | `0` | `200` |
| `degraded` | at least one `degraded`, none `fail` | `0` | `503` |
| `fail` | at least one `fail` | `2` | `503` |

- Checks: `git` (clean tree unless skipped), `policy` (valid TOML and sandbox
  mode), `store` (WAL journal and schema, or markdown backend noting configured
  `postgres`/`redis` env vars when `--db` is unset), `ledger` (parseable JSONL).
- A degraded CLI run still exits `0`; the readiness probe is the strict gate.
- `--repo-policy` is the flag name here. The `policy` command spells the same
  override `--repo`; see [Configuration](configuration.md).

## 5. Metrics

```console
$ teamwork metrics                                   # Prometheus text (default)
$ teamwork metrics --format prometheus               # the same text, explicitly
$ teamwork metrics --format otlp                     # OpenTelemetry JSON on stdout
$ teamwork metrics --format otlp --export --endpoint URL
```

| Output | Meaning |
|---|---|
| `prometheus` | `# TYPE` lines plus samples; scrapeable text |
| `otlp` | one resource-metrics JSON document; `otel` is accepted as the same stdout choice |
| `--export --endpoint URL` | POST the OTLP document to the endpoint; exit `2` on export failure |

`teamwork metrics` measures workspace and ledger state:

| Metric | Type | Source |
|---|---|---|
| `teamwork_open_tasks` | gauge | tasks whose status is not `done` |
| `teamwork_review_queue_unclaimed` | gauge | open review items |
| `teamwork_reviewer_lanes` | gauge | reviewer instances |
| `teamwork_ledger_records_total` | counter | non-empty ledger lines |
| `teamwork_lane_packet_bytes` | gauge | lane packet bytes summed from `Runtime/Lanes/L-*.json` |
| `teamwork_lane_tokens_total` | counter | lane total tokens summed from `Runtime/Lanes/L-*.json` |

`GET /metrics` on the HTTP control plane exposes a separate in-memory runtime
series for the running `serve` process (`teamwork_requests_total`,
`teamwork_in_flight`, `teamwork_webhooks_total`); it does not compute the
workspace gauges emitted by `teamwork metrics`.

- Every `teamwork metrics` sample carries `team="<project directory name>"`.
- An endpoint that refuses the POST is an error verdict, not a silent success.

## 6. SLO evaluation

```console
$ teamwork slo evaluate [--json]
```

| Threshold | Default | breach action | severity |
|---|---|---|---|
| `max_review_p90_minutes` | `15.0` | `scale_reviewers` | high |
| `max_merge_stall_hours` | `2.0` | `reclaim_stalled` | high |
| `max_rework_rate` | `0.30` | `alert_webhook` | medium |
| `max_open_tasks` | `50` | `circuit_break` | high |

- A breach is strictly greater than the threshold; equality is not a violation.
- `teamwork slo evaluate` reads `Ledger.jsonl` and open tasks, evaluates
  thresholds, and prints violations on stdout (or JSON with `--json`); the CLI
  does not emit `slo.remediate.<action>` events on `EventBus`.
- Override defaults with `TEAMWORK_SLO_REVIEW_P90_MINUTES`,
  `TEAMWORK_SLO_MERGE_STALL_HOURS`, and `TEAMWORK_SLO_REWORK_RATE`.
- Exit `2` when any violation has `severity == "high"`, and `0` otherwise
  (including clean runs and medium-only violations).

## 7. Policy and federation

```console
$ teamwork policy [--org PATH] [--repo PATH] [--json]
$ teamwork policy --check-path PATH [--check-path PATH ...] [--json]
$ teamwork policy --tokens N [--usd AMOUNT] [--json]
$ teamwork federate --manifest PATH [--json]
```

| Command mode | Output | Exit `2` when |
|---|---|---|
| `policy` (no checks) | `policy_version`, `sandbox_mode`, `require_signed_ledger`, caps | policy file unreadable or invalid |
| `policy --check-path` | `profile=fast\|standard\|deep`, `protected=<paths>\|none` | any path is protected |
| `policy --tokens/--usd` | `budget_allowed=true\|false` plus `budget_reason` lines | hard-stop budget exceeded |
| `federate` | `ready=<keys>`, `wave-N=<keys>` | cycle, missing dependency or bad manifest |

- A federation manifest is TOML: `[[tasks]]` entries with `repo`, `id`, optional
  `status` (default `todo`) and `deps` as `repo:T-0001` strings.
- `--json` on `federate` prints `{"ready":[...],"waves":[[...]]}`.
- [Configuration](configuration.md) documents the policy layering and the
  default protected paths and caps.

## 8. SQLite backup and restore drill

```console
$ teamwork db --path PATH backup   --dest PATH
$ teamwork db --path PATH restore  --src PATH [--force]
$ teamwork db --path PATH verify
$ teamwork db --path PATH migrate
```

| Verb | What it does | Refusal |
|---|---|---|
| `backup` | `wal_checkpoint(TRUNCATE)`, then SQLite online copy to `--dest` | source missing → exit `2` |
| `restore` | copy `--src` through a temp file, check integrity, replace atomically | destination exists without `--force` → exit `2` |
| `verify` | read-only `integrity_check`, schema version, journal mode | unreadable db → `ok:false` |
| `migrate` | apply store migrations and report `from`/`to` versions | unreadable db → exit `2` |

Run this drill on a scratch copy before an upgrade and record every number:

| Step | Command | Field to record |
|---|---|---|
| 1 | `teamwork db --path ./state/teamwork.db verify` | `integrity`, `schema_version`, `journal_mode` |
| 2 | `teamwork db --path ./state/teamwork.db backup --dest ./backups/pre-upgrade.db` | `ok`, `bytes`, `checkpoint` |
| 3 | `teamwork db --path ./backups/pre-upgrade.db verify` | `integrity=ok` |
| 4 | move the live db aside, then `teamwork db --path ./state/teamwork.db restore --src ./backups/pre-upgrade.db` | `ok`, `rows` |
| 5 | repeat step 4 without moving the db aside | refusal naming `force=True` |
| 6 | `teamwork db --path ./state/teamwork.db migrate` | `from`, `to`, `ok` |
| 7 | `teamwork health --json --db ./state/teamwork.db` | store check `ok` |

- No row loss is the pass condition: `rows` after step 4 equals the count before
  step 2, measured with the same command over the same tables (`records` and
  `events`).
- `checkpoint:true` in step 2 proves the WAL was truncated before the copy.
- Restore clears stale `-wal` and `-shm` sidecars and uses an atomic rename, so a
  crash during the drill leaves the previous database in place.
- Keep the backup outside the git work tree; never commit a database file.

## 9. Upgrade and rollback

| Phase | Upgrade | Rollback |
|---|---|---|
| 1. freeze | stop new lanes and `SIGINT` the control plane | stop new lanes and the control plane |
| 2. preserve | `teamwork ledger verify`, `teamwork ledger export` | keep the failing revision and its logs |
| 3. snapshot | the backup drill in section 8 | `teamwork db --path PATH restore --src PATH --force` |
| 4. change | install the reviewed package revision | reinstall the previous reviewed revision |
| 5. verify | `teamwork --version`, `teamwork selftest`, `teamwork health --json` | repeat the same three commands |
| 6. resume | restart `teamwork serve` with the rotated key | restart with the prior key |

- Tags and public releases are the CEO's step; only the Release Engineer pushes,
  and only a revision the Reviewer passed.
- Rollback is an irreversible action when it rewrites published state; record
  the authorization before taking it.
- Record the upgrade or rollback as a decision with the command and its observed
  output as evidence.

## 10. Incident response and escalation

| Symptom | First command | Action |
|---|---|---|
| `/readyz` returns `503` | `teamwork health --json` | fix the named failing check; re-probe |
| webhook `401 invalid_signature` | compare the sender's key id | rotate the key in the environment and restart |
| webhook `400 invalid_json` | inspect the raw body | repair the sender's payload |
| ledger chain broken | `teamwork ledger verify` | stop merges, escalate to the CEO |
| review queue stalled | `teamwork review --queue`, `teamwork board` | scale reviewers or reclaim a dead lane |
| federation cycle | `teamwork federate --manifest PATH` | fix the manifest; exit `2` is fail-closed |
| policy hard stop | `teamwork policy --tokens N --usd AMOUNT` | escalate to the CFO for a budget change |
| store not WAL | `teamwork db --path PATH verify` | migrate, then re-run the backup drill |

- Prove a defect before fixing it: `teamwork task add --bug` needs a
  `tests repro` record with the failing run.
- Escalate internally along the reporting line; a dispute goes to the CEO plus
  CTO plus CFO tribunal after three rounds.
- Contact the user only for an authorization of an irreversible or external
  action, a change to goal or budget, a genuine ambiguity, or the final report.
- Security findings go to the Security Auditor; never weaken auth or TLS to keep
  a service up.

## 11. Security boundary

| Rule | Reason |
|---|---|
| Bind `127.0.0.1` on hosts; require `TEAMWORK_CONTROLPLANE_TOKEN` behind Ingress | `/metrics` and `/readyz` expose operational state unless Bearer-authenticated |
| Enforce `NetworkPolicy` and TLS termination at Ingress | control plane speaks plain HTTP internally |
| Signing key from the environment only | never commit, never log, never paste into a ticket |
| `--signing-key-env` must name a non-empty variable | startup refuses with exit `2` |
| Verify `X-Teamwork-Signature` on every webhook | unsigned events are rejected with `401` |
| Rotate by setting a new value then restarting `serve` | old keys stop working at once |
| Keep `.env` and `*.pem`/`*.key` gitignored | the shipped `.env.example` holds placeholders only |
| Run `privacy_scan.py --tree --history` before merge | catches leaked keys and personal data |

- Request logging is suppressed in the control plane, so bodies and signatures
  do not reach stdout or a log file.
- Rotation checklist: generate a new key, update the process environment,
  restart `serve`, update the sender, confirm `202` with the new key and `401`
  with the old one.

## 12. Exit codes

| Code | Meaning here |
|---|---|
| `0` | success; `health` also returns `0` for `degraded` |
| `1` | generic error or gate refusal |
| `2` | usage error, missing signing key, failed policy gate, federation cycle, failed db operation or export failure |
| `3` | nothing to dispatch or no match |
| `4` | lock timeout; wait, never delete a live lock |
