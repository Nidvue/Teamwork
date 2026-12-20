# CLI: audit and control - Nidvue Teamwork

Owner: Technical Writer.

Related: [Home](../index.md) · [CLI reference](cli.md)

The audit trail and the controls that read it: ledger, trace, coordination,
throughput, graph, hunt, loop, model routing, orchestrator and the auxiliary scripts.

This page is one part of the [CLI reference](cli.md) set; the overview lists every group.

## Audit and control

### `ledger`

```text
teamwork ledger {show,verify,repair,export,resign} ...
```

The append-only, hash-chained audit trail.

#### `ledger show`

```text
teamwork ledger show [--tail TAIL] [--action ACTION] [--actor ACTOR] [--target TARGET]
```

Inspect the trail.

#### `ledger verify`

```text
teamwork ledger verify [--reconcile]
```

Recompute the hash chain. `--reconcile` repairs a head cache left by a crash.

#### `ledger repair`

```text
teamwork ledger repair --by BY --reason REASON [--force REASON]
```

Drop a torn tail and record the repair.

#### `ledger export`

```text
teamwork ledger export [--dry-run] [--by BY]
```

Write an externally verifiable audit manifest (`docs/Team/AuditManifest.json` and `docs/Team/AuditManifest.md`).

#### `ledger resign`

```text
teamwork ledger resign [--old-key-env NAME] [--by BY]
```

Re-sign every signature in `Ledger.signatures.jsonl` under the key named by
`TEAMWORK_LEDGER_KEY_ENV`, preserving each payload and its order, then append a
`ledger.resign` event and verify. Pass `--old-key-env` to verify previous
signatures before rotating. Use it after rotating the key: run it with the new
key exported, delete the old key from the shell, and run `ledger verify`. The
command refuses without a configured key and leaves the sidecar byte-identical on
an unreadable line.

### `trace`

```text
teamwork trace HANDLE [--full]
```

Follow one task, criterion, test or PR through every record. Free-text evidence
(evidence, findings, review notes, dispute rounds, rulings) is clipped at 600
characters with an `... (+N chars: --full)` marker; `--full` prints it whole.

### `coordination`

```text
teamwork coordination [--strict] [--json] [--commit]
```

Coordination health from the records the team already writes: duplicate
branches/tasks/shared references, verification lanes on one model, review
evidence copied from the author, reviewer monoculture, abandoned PRs, merge
fraction, and slot starvation. Stale open PRs remain `audit`'s check. The default
report is diagnostic; `--strict` exits `1` while a high-severity finding is open
and is the milestone gate; `--commit` appends the result to the ledger; `--json`
is machine-readable. Mechanisms and the failure each check addresses:
`references/Coordination.md`.

### `throughput`

```text
teamwork throughput [--json]
```

Read-only measured report from the ledger and the tree: top actions; review
claim -> verdict count, p50/p90/max; pass/fail verdicts; targets with more than
one verdict; queue depth per role; instance count; and surface bytes (AGENTS,
SKILL, startup range, Archive, Decisions, Plan, docs/Team, largest TaskQueue)
with a `//4` token estimate. `--json` prints one object with the same fields. It
writes no file and no ledger record; re-run it at the revision you quote.

### `links`

```text
teamwork links [--no-reciprocity]
```

Check markdown cross-links, external URLs and back-links. `--no-reciprocity`
skips the bidirectional back-link requirement. Exit code `1` when issues exist.

### `audit`

```text
teamwork audit [--stale-days STALE_DAYS] [--no-gates] [--json]
```

Find fabricated completions, stale work, duplicates, LFS problems and link
health. `--no-gates` skips the completion gates `loop` owns (used mid-flight by
`preflight`). `--json` emits `{"ok": bool, "problems": int, "lines": [...]}`.

### `code-scanning`

```text
teamwork code-scanning [--commit] [--limit N] [--full]
```

Read the forge's open code-scanning alerts and route each one to the role that
owns the file. The Release Engineer owns this gate: an `error`, `critical` or
`high` alert on the default branch is a known defect in the revision that ships.
Without `--commit` it only prints the plan
(`<number> [<severity>] <rule> <path>:<line> -> <role>`); with it, one `P0` task
per (owner, rule, file) is filed in that role's queue, carrying the alert
numbers and the `gh api` command as evidence. Re-running is safe: a title
already in the queue is not duplicated.

Exit codes:

| Code | Meaning |
|---|---|
| `0` | the alerts were read and none blocks the release |
| `1` | a blocking alert is open - with or without `--commit`, filing a fix does not close the gate |
| `2` | the alerts could not be read: no origin, no `gh`, no auth, no scanner, non-JSON output |

Routing follows `SCAN_ROUTE` (loaded from `teamwork.config.json`, falling back
to `DEFAULT_SCAN_ROUTE` in `src/teamwork/config.py`). `DEFAULT_SCAN_ROUTE` maps
`.github/**` to the Release Engineer, `scripts/**`, `src/**` and `tests/**` to
the Developer, `docs/**` to the Technical Writer, `templates/**`, `roles/**`
and `references/**` to the CEO, and `README.md` and `assets/**` to the Designer.
This repository's `teamwork.config.json` adds more specific rules ahead of
those defaults: `scripts/privacy_scan.py` and `docs/Team/AuditReport.md` to the
Security Auditor, `docs/Team/Architecture.md` to the Architect, and
`docs/Team/Release.md` to the Release Engineer. An alert with no file, or a file
no pattern covers, goes to the Release Engineer.

Exit `2` is the honest degraded mode: a host that is not a forge, has no `gh`,
is unauthenticated, or has code scanning disabled prints
`- cannot verify: unreadable: ...` and never `no open alert`, because nothing was
verified. Fixing the code is the normal close; dismissing an alert is a Security
Auditor triage with a recorded reason, never a silent one.

### `loop`

```text
teamwork loop [--full]
```

Stop-condition check: may the team stop? Prints `STOP` or `CONTINUE` with
reasons. Detail past 220 characters is clipped by default; `--full` prints every
line whole.

### `graph`

```text
teamwork graph [--cut EDGE] [--check] [--json]
```

The dependency graph between open tasks, read from the role queues - the layer a
loop cannot see. It prints the **waves** (one wave runs in parallel), the
**critical path** (the chain that gates the finish), and every edge with the number
of waves it costs: `--cut '<dep> <- <task>'` prints the same graph without that one
arrow, so a serial step is justified by a measurement instead of a habit. An edge
whose two ends share no feature, area or tag is listed as *unproved*: name the
payload that travels along it, or delete the arrow. A dependency on a task that is
already `done` is satisfied and is not an edge.

`--check` exits 1 on a dependency cycle, a dangling dependency or a duplicate open
id - the same invariants the record writes already refuse, asked of the tree as it
stands. `--json` carries the same data for a script.

```console
$ teamwork graph
# Task graph (4 open node(s), 2 edge(s), 3 wave(s))

## waves (one wave runs in parallel)
1. ceo:T-0001 Research the vendor list, developer:T-0002 Add the schema test
2. ceo:T-0002 Draft the pricing sheet
3. developer:T-0001 Wire the parser

## critical path (shortening anything else shortens nothing)
ceo:T-0001 -> ceo:T-0002 -> developer:T-0001
```

### `hunt`

```text
teamwork hunt TOPIC [--run CMD] [--rounds N] [--dry N] [--timeout SECONDS]
                  [--reject TEXT] [--reset] [--json] [--by AGENT]
```

A bounded discovery loop for open-ended work - a bug hunt, a research sweep, an
audit - where the honest stop condition is "two rounds in a row found nothing new",
not "the attempt budget ran out". `--run` names a command that prints **one finding
per line**; each round counts the lines this loop has never reported, and the loop
stops after `--dry` consecutive empty rounds (default 2) or `--rounds` (default 6).

State lives in `Runtime/Hunt/<topic>.json` and keeps every key ever seen **and**
every key rejected, so a second run continues instead of rediscovering the same
dead ends. `--reject TEXT` marks a dead end (substring, case-insensitive, repeatable)
and `--reset` forgets everything. Without `--run`, the command prints what the loop
already saw and threw away.

A loop that spends its rounds still finding things has not converged: it prints
`STALLED`, opens an attention item naming the topic, and exits 1. Exit 0 means
converged.

```console
$ teamwork hunt 'flaky tests' --run './scripts/flaky.sh' --by ceo
## round 1: 2 fresh
- test_a flaky
- test_b flaky
## round 2: 0 fresh
## round 3: 0 fresh

> STOP - converged after 3 round(s): 2 dry round(s) in a row
```

### `version`

```text
teamwork version
```

Print the version and exit (same as `--version`).

### `selftest`

```text
teamwork selftest
```

Offline smoke test of the install; no network, no workspace required.

### `model` - per-agent configuration and automatic routing

```text
teamwork model set <role|instance> --provider P --model M
teamwork model get <role|instance>
teamwork model list
teamwork model auto [--apply] [--allow-switch --reason '<who asked>'] [--json]
```

The skill ships no model and calls no LLM API: every agent runs through the host's
own API, so the model is a property of the **agent**, not of the project.

- `set` writes a role default, or an instance override when the name carries an
  instance suffix (`developer-1`). The instance wins over the role.
- `get` prints the effective model and where it came from (`agent`, `role` or
  `unset`); `list` prints the whole roster.
- `auto` reads the **runtime environment** - the running agent host and the model
  it exposes - and plans the strongest available model for the decision lanes
  (Reviewer, Architect, Security Auditor, CEO, CTO) and the economy model for the
  mechanical lanes (developers, testers, writers, formatting, link checks).
  Automatic routing is off by default: it is a dry run, and `--apply` alone refuses
  to change pinned `Settings.json["Models"]` entries. Only an explicit demand switches lanes:
  `--apply --allow-switch --reason '<who asked>'` writes the plan and records the
  reason in the ledger as `model.auto`. It never invents a model id: a lane with
  nothing available is reported `unset` together with the variable to set
  (`TEAMWORK_MODEL_STRONG`, `TEAMWORK_MODEL_ECONOMY`).
  `TEAMWORK_AGENT_HOST` pins host detection when the markers are ambiguous. It
  also pins the display gate: the host whose package declares `pi.extensions`
  draws the `extensions/tw-status.ts` widget (setWidget/setStatus) and the TUI
  host draws the `plugins/tw-status` status/footer line via `home.footer.status`.
  There is no right-sidebar panel and no widget on any other host, where
  `ui status` stays a read-only diagnostic; npm remains the install/update path.

Automatic routing policy: [references/Concurrency.md](https://github.com/Nidvue/Teamwork/blob/main/references/Concurrency.md).

### `orchestrator` - two-tier planner/executor dispatch

```text
teamwork orchestrator status [--json]
teamwork orchestrator enable [--planner <provider/model>] [--executor <provider/model>]
                             [--reviewer-alt <provider/model>] [--mode roles|two-phase]
                             [--allow-expensive] --allow-switch --reason <reason>
teamwork orchestrator disable [--by <agent>] --reason <reason>
teamwork orchestrator plan <role> <T-id> [--file <plan.md>] [--validate]
teamwork orchestrator handoff <role> <T-id> --to execute|replan|escalated [--reason <reason>]
```

Two-tier orchestrator mode is **on by default** (`TEAMWORK_ORCHESTRATOR=two-phase`).
Opt out with `TEAMWORK_ORCHESTRATOR=off` or `orchestrator disable --reason <reason>`.
Offline discovery selects an available `balanced` planner and `economy` executor;
`expensive` models are never auto-selected without explicit opt-in
(`--allow-expensive` or `TEAMWORK_ALLOW_EXPENSIVE=1`) and downgrade automatically
past `MaxExpensiveRuns` or `MaxPlannerTokenShare`. Model-blind launchers degrade
cleanly to single-phase execution. Static `model auto --apply` stays off by
default so pinned `Settings.json["Models"]` entries never change without explicit
demand.

- `orchestrator status` prints the active mode (`two-phase`, `roles`, or `off`),
  configured planner/executor/alt models, budgets, and per-task phase counts.
  `--json` emits the same state for scripts.
- `orchestrator enable` activates or overrides `roles` or `two-phase` dispatch.
  `--planner` and `--executor` are optional when offline discovery finds both
  tiers; pass `--allow-expensive` to permit `expensive`-tier models, optional
  `--reviewer-alt` for Reviewer decorrelation, `--allow-switch`, and `--reason`.
- `orchestrator disable` turns orchestrator mode off and records `--reason`
  and optional `--by <agent>`.
- `orchestrator plan` writes or validates the Plan Handoff Packet for `<role>`
  and `<T-id>`. Pass `--file <plan.md>` to register an authored plan and
  `--validate` to verify all five required sections before handoff.
- `orchestrator handoff` advances `<role>/<T-id>` to `execute`, `replan`, or
  `escalated` with an optional `--reason` recorded in task state.

#### Two-phase Plan Handoff Packet

State lives in `Runtime/Orchestrator/<role>-<T-id>.json`, and each versioned
packet lives at `Agents/<Instance>/Plans/<T-id>-plan-v<N>.md`. Every packet has
five required sections:

1. `## 1. Objective & Non-Goals`
2. `## 2. Owned Files & Symbol Targets`
3. `## 3. Atomic Execution Steps`
4. `## 4. Verification Commands`
5. `## 5. Re-plan if:`

`fast` tasks skip planning and run straight on the executor tier. `standard` and
`deep` tasks run `plan` (`8` minutes / `10` tool calls on the planner tier), then
`execute` (compact packet on the executor tier). A task moves to `replan` on
`LANE-RESULT: replan <trigger + evidence>`, a non-mechanical review failure or
`review_fails >= 2`, or base drift on owned files. After `MaxReplans` (`2`), it
moves to `escalated` and runs directly on the planner tier.

#### Orchestrator environment variables and `Settings.json` keys

| Environment variable | `Settings.json` key | Default | Meaning |
|---|---|---|---|
| `TEAMWORK_ORCHESTRATOR` | `Orchestrator`, `OrchestratorMode` | `two-phase` | `two-phase`, `roles`, or `off` dispatch mode (`off` opts out) |
| `TEAMWORK_ALLOW_EXPENSIVE` | `AllowExpensive` | `false` | allow auto-selecting `expensive`-tier models (`--allow-expensive`) |
| `TEAMWORK_MAX_EXPENSIVE_RUNS` | `MaxExpensiveRuns` | unset | cap on `expensive`-tier runs before automatic downgrade |
| `TEAMWORK_MAX_PLANNER_SHARE` | `MaxPlannerTokenShare` | unset | cap on planner-tier token share before automatic downgrade |
| `TEAMWORK_MODEL_PLANNER` | - | unset | planner-tier `provider/model` override |
| `TEAMWORK_MODEL_EXECUTOR` | - | unset | executor-tier `provider/model` override |
| `TEAMWORK_MODEL_ALT` | - | unset | alternate model for verification lanes under `--allow-switch` |
| `TEAMWORK_PLAN_MINUTES` | `PlanMinutes` | `8` | wall-clock planning budget in minutes |
| `TEAMWORK_PLAN_TOOL_BUDGET` | `PlanToolBudget` | `10` | tool-call budget for one planning pass |
| `TEAMWORK_MAX_REPLANS` | `MaxReplans` | `2` | replan cap before `escalated` runs on the planner tier |
| `TEAMWORK_LANE_ENV_ALLOWLIST` | `LaneEnvAllowlist` | unset | comma-separated extra environment variable names passed into lanes |

### Token-budget and handle extensions

```text
teamwork load <agent> [--compact] [--since-epoch]
teamwork tests list [--full] [--rev <sha>] [--area <area>]
teamwork archive --task <role>/<T-id>
teamwork trace <role>/<T-id>
```

- `load <agent> --compact --since-epoch` tracks a per-instance delta watermark
  in `Runtime/LoadState/<Instance>.json` and omits entries already seen in the
  current epoch.
- `tests list` prints a one-line clipped summary per record by default; pass
  `--full` for full rows, `--rev <sha>` to filter by revision, and `--area <area>`
  to filter by test area.
- `archive --task <role>/<T-id>` and `trace <role>/<T-id>` accept role-qualified
  handles to disambiguate matching task ids across queues.
- Retries and rework passes emit delta packets (previous findings, changed
  paths, failed criterion), and unchanged revisions reuse cached preflight
  verdicts.
- Token and byte telemetry is exported via `teamwork metrics` (Prometheus text
  and OpenTelemetry JSON) alongside the ledger-derived counts.

### `imaging probe`

```text
teamwork imaging probe [--json]
```

The Designer's capability probe for **generated raster assets**. It is offline by
design: it reads environment variables and `PATH` only, never the network, so it
cannot leak a prompt or hang.

Resolution order: `TEAMWORK_IMAGE_MODEL` (explicit override) ->
`TEAMWORK_IMAGE_PROVIDER` -> the first ambient provider with a ranked image
model, in the order openai, google, black-forest-labs, stability, replicate,
local, ollama-cloud. "Best quality" is the first generally available model of the
detected provider, ranked in `teamwork.engine.IMAGE_MODEL_RANKING`.

When no model is detected it prints the fallback ladder instead of failing:
local model, then a hand-authored SVG. The full process - plan one prompt per
asset in `docs/Team/Design.md`, generate at least four candidates off one seed
base, review every candidate visually, improve the winner until it passes,
integrate, record evidence - plus the privacy and licence red lines, is the
Designer's own policy in
[`roles/designer.md`](https://github.com/Nidvue/Teamwork/blob/main/roles/designer.md).

### `evolution`

```text
teamwork evolution check [--json]
teamwork evolution snapshot [--json]
```

The self-evolution ledger in `docs/Team/Evolution.md`. `check` exits `1` naming
every table or row that breaks a close rule (a missing verdict, a known issue past
its due revision, a level claim with no evidence), and `snapshot` prints the
current cut with its ledger id so two readings of the same numbers can be
compared. Both are read-only.

## Auxiliary scripts

### `scripts/privacy_scan.py`

```text
python3 scripts/privacy_scan.py [--tree] [--staged] [--history] [--stores] [--all]
                                [--allow FILE] [--root DIR] [--json]
                                [--reveal] [--reveal-to PATH] [--quiet]
```

The privacy gate. It fails (exit `1`) on personal data, credentials, private
domains, absolute home paths and agent-host configuration in the tracked tree,
the index, the full git history, and local team memory stores (`--stores`,
never committed). `--tree`, `--staged`, `--history` and `--stores` combine;
`--all` sets `--tree`, `--staged` and `--history`; the default is `--tree`.
Exit `2` is a usage or git error. CI runs `--tree --history --allow
.github/privacy-allow.txt`, and local `make privacy` adds `--stores`.

**No character of a matched value reaches stdout or stderr.** There is
deliberately no flag that sends a secret to a log: a log line survives the session
(CI logs are retained and world-readable, terminals are recorded, `tee` output
outlives the shell), and a partly masked preview such as `ev***et` already hands
the first and last characters of a credential to every reader of that log.

Plain output therefore names the rule, not the value -
`src/mod.py:12: [critical/api-token] <redacted-api-token>` - which says what fired
and where. The value itself is held outside the report record, so no reporting
sink (the text line, `--json`, a CI annotation) can serialise it by accident.

| Option | Meaning |
|---|---|
| `--reveal` | append a stable fingerprint to each finding line - `sha256:` plus 12 hex characters of the unsalted SHA-256 of the full value. Use it to tell two findings apart or to confirm that a rotated secret really is gone. It is not usable as the credential and does not embed any prefix of it |
| `--reveal-to PATH` | write the raw matched values to a file you name, for local remediation only. The file is created `0600` and **refuses to overwrite** an existing path (exit `2`); each line is `location<TAB>rule<TAB>fingerprint<TAB>value`; a `WARNING` naming the file is printed to stderr; a partial file is deleted on error |
| `--json` | machine-readable report. It carries the same rule-named evidence; the raw value is not an item of any finding, so it is not in the JSON either |
| `--quiet` | only the one-line `PASS`/`FAIL` summary |
| `--allow FILE` | allowlist, one regular expression per line with an optional `# reason` |

Remediation workflow: run with `--reveal` to locate and identify, then
`--reveal-to /a/path/only/you/can/read` to recover the exact strings, rotate the
credential, delete the file, and rewrite history if it was committed. Never pass
`--reveal-to` in CI, never commit the output, and never paste it into a ticket or
a chat - the file is plaintext by construction.

## The rest of the reference

- [CLI reference](cli.md) - every command, grouped by job.
- [CLI: records and knowledge](cli-records.md) - learning, context, criteria and tests.
- [CLI: review and governance](cli-review.md) - review, archive, decisions, disputes, red lines, skills.
- [CLI: feature teams and git workflow](cli-workflow.md) - features, branches, PRs, commits, hooks.
- [CLI: audit and control (this page)](cli-audit.md) - ledger, trace, coordination, loop, model, orchestrator, scripts.
