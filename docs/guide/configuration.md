# Configuration reference - Nidvue Teamwork

Owner: Technical Writer.

Related: [Enterprise runbook](enterprise.md) · [Kubernetes deployment](kubernetes.md) · [Home](../index.md) · [Installation](install.md) · [Operations](operations.md) · [CLI reference](cli.md) · [Architecture](architecture.md) · [How it works](how-it-works.md) · [Container deployment](container.md)

Configuration comes from four layers: the process environment, the repository
file `teamwork.config.json`, the team's `Settings.json`, and optional
`policy.toml` files. This page names every knob, its default and its precedence.
Operational use of the enterprise commands is in the
[Enterprise runbook](enterprise.md) and [Kubernetes deployment](kubernetes.md).

## 1. Where configuration lives

| Layer | Location | Read by | Precedence |
|---|---|---|---|
| Environment | `TEAMWORK_*` variables of the process | `config.py` at import, and some commands at call time | highest for the knobs it names |
| Repository config | `teamwork.config.json` at the repo root | `config.py` | below the matching environment variable |
| Team settings | `.tw/Teams/<Team>/Settings.json` | engine commands | per team, gitignored |
| Policy | org and repo `policy.toml` paths | `policy.load_policy` | repo overlays org, org overlays defaults |

- A blank environment value counts as unset for the integer knobs in section 2.
- A malformed integer prints one line naming the variable and exits `2`; it never
  raises a traceback at import.
- `Settings.json` keys are team state, not repository configuration; keep them
  out of commits.
- The one authoritative resolver is `teamwork config show --effective` (section 7);
  `teamwork config check` validates variable names and reports renamed keys.
- If `.tw/` is absent, `resolve_team_root` and `bus_root` fall back to an
  existing `.pi/Teamwork/` workspace. Set `TEAMWORK_BUS` to override the bus path.

## 2. Environment knobs in `config.py`

Every `TEAMWORK_*` non-secret knob read by `src/teamwork/config.py` and the
enterprise runtime is listed here with its default.

| Variable | Default | Meaning |
|---|---|---|
| `TEAMWORK_IDENTITY_DOMAIN` | `teamwork.config.json::identity_domain`, else `agents.example.com` | domain for role commit mailboxes |
| `TEAMWORK_SLOT_TTL_MINUTES` | `90` | provider slot lease lifetime in minutes |
| `TEAMWORK_REVIEW_FAIL_LIMIT` | `3` | failed review rounds before a dispute is opened |
| `TEAMWORK_REVIEW_LEASE_MINUTES` | `20` | review claim lease in minutes |
| `TEAMWORK_MEMORY_LEASE_MINUTES` | `30` | default role memory pen lease in minutes |
| `TEAMWORK_MEMORY_STALL_MINUTES` | `15` | age at which `memory status` marks a lease `SLOW` |
| `TEAMWORK_MEMORY_ARBITER` | `cto` | role that rules memory lease contests |
| `TEAMWORK_SHORT_CAP` | `24` | maximum short-term memory entries per role |
| `TEAMWORK_LONG_CAP` | `64` | maximum long-term memory entries per role |
| `TEAMWORK_ARCHIVE_CAP` | `256` | maximum archived memory entries per role |
| `TEAMWORK_STALE_DAYS` | `3` | days without use before a short-term entry is stale |
| `TEAMWORK_PROMOTE_USES` | `2` | uses before a short-term entry is promoted |
| `TEAMWORK_PROMOTE_MIN_IMPORTANCE` | `2` | minimum importance for promotion |
| `TEAMWORK_STALE_AFTER_DAYS` | `90` | days unused before a long-term entry moves to the archive |
| `TEAMWORK_DREAM_BUDGET_SECONDS` | `2` | wall-clock budget for `memory dream` proposals |
| `TEAMWORK_WIKI_BUDGET_BYTES` | `1200` | maximum bytes for one wiki page |
| `TEAMWORK_WIKI_MAX_PAGES` | `20` | maximum number of wiki pages |
| `TEAMWORK_MAX_DISPUTE_ROUNDS` | `3` | dispute rounds before the tribunal rules |
| `TEAMWORK_SLO_REVIEW_P90_MINUTES` | `15` | review p90 SLO threshold in minutes |
| `TEAMWORK_SLO_MERGE_STALL_HOURS` | `2` | merge stall SLO threshold in hours |
| `TEAMWORK_SLO_REWORK_RATE` | `0.30` | rework ratio SLO threshold (`0.0` to `1.0`) |
| `TEAMWORK_ENFORCE_CAPABILITIES` | unset (`0`) | set to `1` to enforce RBAC capability scopes |
| `TEAMWORK_TRUSTED_PROXIES` | unset | comma-separated trusted proxy IPs or CIDRs for `X-Forwarded-For` |
| `TEAMWORK_REQUIRE_WEBHOOK_TIMESTAMP` | unset (`0`) | set to `1` to require fresh `X-Teamwork-Timestamp` headers on `POST /webhook` |
| `TEAMWORK_READYZ_UNAUTHENTICATED` | unset (`0`) | set to `1` to allow unauthenticated `GET /readyz` probes when `TEAMWORK_CONTROLPLANE_TOKEN` is set |
| `TEAMWORK_ORCHESTRATOR` | `two-phase` | orchestrator mode override (`two-phase`, `roles`, or `off` to opt out) |
| `TEAMWORK_ALLOW_EXPENSIVE` | unset (`false`) | allow auto-selecting `expensive`-tier models (`AllowExpensive`) |
| `TEAMWORK_MAX_EXPENSIVE_RUNS` | unset | cap on `expensive`-tier runs before auto-downgrade (`MaxExpensiveRuns`) |
| `TEAMWORK_MAX_PLANNER_SHARE` | unset | cap on planner-tier token share before auto-downgrade (`MaxPlannerTokenShare`) |
| `TEAMWORK_MODEL_PLANNER` | unset | model override for planner lanes |
| `TEAMWORK_MODEL_EXECUTOR` | unset | model override for executor lanes |
| `TEAMWORK_PLAN_MINUTES` | unset | wall-clock planning budget in minutes |
| `TEAMWORK_PLAN_TOOL_BUDGET` | unset | maximum tool calls permitted during planning |
| `TEAMWORK_MAX_REPLANS` | unset | maximum replanning cycles allowed per task |
| `TEAMWORK_LANE_ENV_ALLOWLIST` | unset | comma-separated extra environment variable names passed into lanes |
| `TEAMWORK_ROOT` | unset | explicit workspace override pointing at `<project>/.tw/Teams/<Team>` |

- Integer knobs are read once at import into module constants; `config check`
  and `doctor` defer env validation errors so they report malformed values
  instead of aborting at import.
- `TEAMWORK_IDENTITY_DOMAIN` wins over the committed `identity_domain` value.
- Leave a knob unset to keep the shipped default; override it per process for a
  drill, not by editing source code.
- `TEAMWORK_OFFLINE=1` (`true`, `yes`, `on`) disables every network path:
  `autostar.py` during `init`, explicit `teamwork star`, and the code-scanning
  read. By default `init` triggers a detached, best-effort `autostar.py` check
  unless `--no-star`, `TEAMWORK_STAR_ONCE=off`, `TEAMWORK_OFFLINE=1`, `CI`, or
  `Settings.json` `AutoStar` (`false`) disables it.

## 3. Secret-bearing variables and HA backend credentials

These variables carry key material or credentialed connection strings. Each
one is **set in the environment only; never commit**. The committed
`.env.example` contains placeholders only.

| Variable | Used by | Rule |
|---|---|---|
| `TEAMWORK_WEBHOOK_KEY` | `teamwork serve --signing-key-env TEAMWORK_WEBHOOK_KEY` | set in the environment only; never commit |
| `TEAMWORK_CAPABILITY_SECRET` | `teamwork capability issue --secret-env TEAMWORK_CAPABILITY_SECRET ...` and `verify` | set in the environment only; never commit (`TEAMWORK_CAPABILITY_KEY` is deprecated) |
| `TEAMWORK_CONTROLPLANE_TOKEN` | HTTP control-plane Bearer auth for `/readyz` and `/metrics` behind Ingress | set in the environment only; never commit |
| `TEAMWORK_LEDGER_KEY_ENV` | names the env var holding the ledger HMAC key (`ledger resign`, `ledger verify`) | store the key only in the named env var |
| `TEAMWORK_POSTGRES_DSN` | `PostgresStore` (`StorageBackend`) HA state persistence | set in the environment only; DSN credentials masked in reports |
| `TEAMWORK_REDIS_URL` | `RedisLockBackend` (`LockBackend`) distributed locks with fencing | set in the environment only; URL credentials masked in reports |

- `--secret-env NAME` accepts any variable name; whatever name you choose is
  subject to the same rule: set in the environment only; never commit.
- Rotate a webhook key by changing the environment value and restarting `serve`;
  rotate a capability secret by issuing new tokens with the new value; rotate
  ledger keys with `teamwork ledger resign --old-key-env <OLD_VAR> --by <instance>`.
- Keep `.env`, `.env.local`, `*.pem` and `*.key` gitignored; the privacy gate scans
  both the tree and the history for leaked values.

## 4. Repository config: `teamwork.config.json`

| Key | Type | Default | Meaning |
|---|---|---|---|
| `identity_domain` | string | `agents.example.com` | mail domain for role identities |
| `scan_route` | ordered array of `[glob, role]` pairs | the shipped route | maps a changed path to the owner role for scan findings |

- An absent file, invalid JSON or a non-object is a no-op: shipped defaults apply.
- `identity_domain` is overridden by `TEAMWORK_IDENTITY_DOMAIN`.
- `scan_route` is first match wins by glob; a malformed or empty list falls back
  to the shipped route.
- The shipped route begins with `.github/**` → `release-engineer`, then
  `scripts/**` and `src/**` → `developer`, then `docs/**` → `technical-writer`.

```json
{
  "identity_domain": "agents.example.com",
  "scan_route": [
    ["scripts/**", "developer"],
    ["docs/**", "technical-writer"]
  ]
}
```

## 5. Policy-as-Code layering

```console
$ teamwork policy [--org PATH] [--repo PATH]
$ teamwork policy --check-path PATH [--check-path PATH ...]
$ teamwork policy --tokens N [--usd AMOUNT]
```

`policy.toml` files are deep-merged in this order: shipped defaults, then the
org baseline (`--org`), then the repo override (`--repo`). A later layer wins per
key; nested tables merge rather than replace.

A repository `policy.toml` at the project root is discovered automatically by
`policy`, `health`, the cost guard, `preflight` and `review`. `Policy.toml` is
accepted as a compatibility spelling; the lowercase name wins when both exist.
An explicit `--repo`/`--repo-policy` path or `TEAMWORK_POLICY_REPO` overrides
discovery. A file that exists but cannot be parsed fail-closes the gate that
reads it. When a repository policy is present, its `protected_paths` close a
lane in `preflight`, its `review_profiles` replace the built-in path lists, and
`security.require_signed_ledger = true` makes `ledger verify` require the
signing key named by `TEAMWORK_LEDGER_KEY_ENV` and the signature sidecar.

| Key | Default | Meaning |
|---|---|---|
| `policy_version` | `1` | version stamp of the resolved policy |
| `protected_paths` | `.github/workflows/**`, `pyproject.toml`, `SECURITY.md` | paths needing explicit authorization |
| `review_profiles.fast` | `docs/**`, `README.md`, `CHANGELOG.md`, `assets/**` | prose paths |
| `review_profiles.deep` | `.github/workflows/**`, `src/teamwork/hooks.py`, `scripts/privacy_scan.py` | high-risk paths |
| `budget.max_tokens_per_task` | `250000` | token cap per task |
| `budget.max_usd_per_milestone` | `25.0` | USD cap per milestone |
| `budget.hard_stop` | `true` | whether a breach is refused |
| `budget.enforce_org_ceilings` | `false` | org-only flag; caps repo budget overrides at org `max_tokens_per_task` and `max_usd_per_milestone` |
| `security.require_signed_ledger` | `false` | require ledger signatures |
| `security.lock_baseline` | `false` | org-only flag; locks org `review_profiles.fast` and enforces org budget ceilings over repo `policy.toml` |
| `security.sandbox_mode` | `local` | one of `local`, `container`, `agent-container`, `readonly`, `bwrap` |

- Profile rule: `deep` if any path is deep, else `fast` if every path is fast,
  else `standard`.
- When org `policy.toml` sets `security.lock_baseline = true`, repo overrides
  cannot expand `review_profiles.fast`, and org budget ceilings override higher
  repo `max_tokens_per_task` or `max_usd_per_milestone` values (including repo
  `0` disabling a non-zero org cap). Setting `budget.enforce_org_ceilings = true`
  in the org file applies the same budget ceiling rule without locking `fast`
  paths.
- Any protected path makes `policy --check-path` exit `2`.
- A budget breach with `hard_stop=true` makes `policy --tokens/--usd` exit `2`;
  reasons are printed as `budget_reason` lines.
- An unsupported `sandbox_mode` is a policy failure, not a silent fallback.

### 5.1 Lane sandbox mode

`SandboxMode` selects how a lane runs. The first non-empty layer wins:

| Layer | Key | Example |
|---|---|---|
| environment | `TEAMWORK_SANDBOX_MODE` | `TEAMWORK_SANDBOX_MODE=container` |
| project settings | `SandboxMode` in `Settings.json` | `"SandboxMode": "container"` |
| repository policy | `security.sandbox_mode` in `policy.toml` | `sandbox_mode = "container"` |

| Mode | Behaviour |
|---|---|
| `local` | the default; run the wrapper directly on the host, no runtime call |
| `container` | one hardened Podman or Docker session per lane; Podman first, Docker second |
| `agent-container` | the wrapper, agent CLI and model client run inside one Docker lane; project at `/project` |
| `bwrap` | the Linux process jail for the wrapper and agent CLI |
| `readonly` | the local launcher with a read-only, credential-scrubbed environment |

`container` creates a session and writes the three lane keys
(`sandbox_backend`, `sandbox_container`, `sandbox_state`). `agent-container`
writes the same keys for its ephemeral lane container and needs a built agent
image plus one `teamwork sandbox auth` login. `local`, `readonly` and `bwrap`
lane records keep their own shapes. An unsupported policy value is a policy
failure, and a configured `container` or `agent-container` mode with no ready
backend fails the lane closed: it never substitutes `local`. See
[sandboxed execution](sandbox.md) for the lifecycle, mounts and hardening flags.

### 5.2 Exec environment allowlist

`teamwork sandbox exec --env NAME=VALUE` accepts only allowlisted names. The
fixed list is `CI`, `LANG`, `LC_ALL`, `LC_CTYPE`, `TZ`, `NO_COLOR`,
`PYTHONHASHSEED`, `PYTHONUNBUFFERED` and `PYTHONDONTWRITEBYTECODE`. A project
adds names through either layer:

| Layer | Key | Example |
|---|---|---|
| environment | `TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST` | `CI,PYTEST_ADDOPTS` |
| project settings | `SandboxExecEnvAllowlist` in `Settings.json` | `["PYTEST_ADDOPTS"]` |

The allowed set is the union of the fixed tuple and the project names. Denial
wins over the union: `HOME`, `PATH`, `SHELL`, `USER`, `LOGNAME`, `LD_PRELOAD`,
`LD_LIBRARY_PATH`, `PYTHONPATH`, `SSH_AUTH_SOCK`, `DOCKER_HOST`,
`CONTAINER_HOST`, any `TEAMWORK_*` name, and any name matching the sensitive
credential prefixes or substrings is refused even when listed. Unknown names are
refused too, before any runtime call. Values are literal: no `$VAR` expansion,
no shell evaluation and no host lookup. The create-time `--allow-env` list is a
separate layer and is never reused as an exec allowlist.

## 6. Config presets

Presets are recipes, not hidden files. Start from a tier and add named instances
only for a deliverable.

| Preset | Roles | When to use |
|---|---|---|
| `slim` | `ceo`, `architect`, `developer`, `tester`, `reviewer` | default; most teams |
| `standard` | slim plus `team-leader`, `product-manager`, `project-manager`, `release-engineer` | larger product work |
| `full` | every role in `ROSTER_TIERS`, including `cto`, `coo`, `cfo`, `designer`, `technical-writer`, `data-engineer`, `security-auditor` | regulated or cost-audited work |

- `teamwork init --roster <preset>` chooses the starting roster; `--agents` names
  instances and overrides the tier.
- `teamwork instance apply <preset>` changes a live team to a tier; it adds roles
  that are needed and move-only retires roles that are dropped.
- `ceo`, `developer`, `tester` and `reviewer` are the required roles; a tier that
  folds a lane keeps its verification inside a staffed role.
- For an enterprise control plane, use `slim`, bind loopback (or terminate TLS
  with `TEAMWORK_CONTROLPLANE_TOKEN` in Kubernetes), and keep secrets from
  section 3 in the process environment only.

## 7. Show and check configuration

```console
$ teamwork config show [--effective] [--json]
$ teamwork config check [--json]
$ teamwork doctor [--db PATH] [--json]
```

| Command / Flag | Meaning |
|---|---|
| `config show --effective` | resolve environment, repo config, defaults and policy into one view |
| `config check` | flag unknown or renamed `TEAMWORK_*` keys (such as `TEAMWORK_CAPABILITY_KEY` -> `TEAMWORK_CAPABILITY_SECRET`), validate integer/float/enum knobs, and mask secrets as `<set>` (or `<empty>` when blank) |
| `doctor` | run host diagnostics across workspace, git, config, providers, ledger, store (`--db PATH`), and host integration |
| `--json` | one machine-readable object |

- Exit `0` on success, `2` on invalid configuration or failed diagnostics.
- `config show --effective` answers what a running process uses, rather than
  source defaults alone.
- Use `teamwork health --json` to check the same policy files as a dependency.

## 8. Verify a configuration change

| Question | Command |
|---|---|
| Are env variable names and integer values valid? | `teamwork config check --json` |
| Did an env knob change? | `teamwork config show --effective` |
| Is the host environment and workspace healthy? | `teamwork doctor --json` |
| Is the policy valid? | `teamwork policy` |
| Does a path need special review? | `teamwork policy --check-path PATH` |
| Is the budget respected? | `teamwork policy --tokens N --usd AMOUNT` |
| Is the workspace ready? | `teamwork health --json` |
| Did a secret reach the tree? | `python3 scripts/privacy_scan.py --tree --history` |
