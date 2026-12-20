# Adapters - running the team on any agent host

Owner: CEO.

Related: [Engineering](Engineering.md) | [Evidence](Evidence.md) | [Docs](Docs.md) | [State](State.md) | [Concurrency](Concurrency.md) | [Coordination](Coordination.md) | [Roles](Roles.md) | [Testing](Testing.md) | [Audit](Audit.md) | [Remotes](Remotes.md)

The team is a **protocol**, not a product feature. Everything normative in this
skill - the workspace format, acceptance-criteria records, the two-stage gate,
the hash-chained ledger, the test-layer matrix, `AGENTS.md` - is host-independent
and lives in files the team owns. Only six operations need a mechanism, and the
engine now provides all six itself:

| # | Operation | Engine mechanism |
|---|---|---|
| 1 | **Spawn a teammate** | `teamwork.py lane start --agent <instance>` - one detached child process, its packet and its record |
| 2 | **Delegate one-shot work** | the same `lane start --task <T-id>` / `--prompt-file <packet>` |
| 3 | **Message an agent** | `Agents/<Name>/Inbox.md` (always was a file), read at the start of every run |
| 4 | **Inspect teammate state** | `teamwork.py lane list|status|logs`, `pulse`, `board`, `WorkLog.md` |
| 5 | **Re-wake on a schedule** | `pulse --commit --spawn` (one async wake: dispatch and return) or `swarm run` (one async wave; `--wait` drains) |
| 6 | **Close the team** | `teamwork.py lane stop <run>` per live lane, then `lane reap` (reconciles, frees slots, recycles the finished seats), then the final report |

A host is now only a **launcher**: a CLI that accepts a prompt and exits. That one
fact is the whole adapter surface - the engine detects the host, or takes a
template. Nothing in a normative step depends on a plugin, an extension, or a
host-private teammate tool.

**A display adapter is optional and one-way.** `status --json` emits the reconciled
table (instance, role, busy/idle, the task and lane it holds, elapsed, progress,
model) so a host can *show* the wave. Two hosts are supported: in **pi** the
renderer is `extensions/tw-status.ts` (setWidget/setStatus), a widget above the
editor and a footer status; in **OpenCode** it is the `plugins/tw-status` TUI
plugin, which claims `home.footer.status` and renders a compact status/footer
line. Both poll that command every 2 s. They read and draw only - they never
start, steer or stop a lane, so the engine stays the single source of truth and a
host without one loses nothing but the picture. There is no right-sidebar panel
and no widget on any other host; `ui status` remains a read-only diagnostic on
every host. `TEAMWORK_AGENT_HOST` pins host detection when the markers are
ambiguous. `TEAMWORK_ROOT` pins the repository, `TEAMWORK_PYTHON` the
interpreter, and the display is drawn once per live lane.

**Shipped is not loaded.** A host reads adapters from its own directories, never
from a skills directory, so a skill-only install carries the renderer and still
draws nothing. In **pi**, `teamwork.py ui install` copies the shipped file to
`<agent>/extensions/` and appends `extensions/tw-status.ts` to
`<agent>/settings.json` once; `ui status` reports both halves without writing and
fails when the host would draw nothing. In **OpenCode**, `ui install` copies the
`plugins/tw-status` files into the host's plugin directory
(`~/.config/opencode/plugins/tw-status`) and prints a config hint only when
auto-discovery needs help - add `"file://<config>/plugins/tw-status"` to the
`plugins` array in `~/.config/opencode/opencode.jsonc` (or `cli.json` for TUI-only
plugins) - but never edits either file. An npm install or update only refreshes
the skill files: run `teamwork ui install` once on the detected host to register
the display, then use `ui status` to check; on any other host no display is
installed or rendered and `ui status` is read-only. `pi install npm:@nidvue/teamwork`
needs none of this: the package declares `pi.extensions`, so the host loads it from
the tarball.

## Host mapping for operation 1

| Host | Default launcher | Notes |
|---|---|---|
| Pi | `pi -p --no-session [--provider P] [--model M] "<packet>"` | `--session-id` instead of `--no-session` with `lane start --resume` |
| Claude Code | `claude -p [--model M] "<packet>"` | |
| opencode | `opencode run [--model M] "<packet>"` | |
| Codex | `codex exec [--model M] "<packet>"` | |
| Gemini CLI | `gemini -p [--model M] "<packet>"` | |
| Cursor | `cursor-agent -p "<packet>"` | `cursor-agent` omits `--model`; select models via `CURSOR_MODEL`, host settings, or `TEAMWORK_LANE_CMD` |
| Antigravity (`agy`) | `agy` CLI (via `ANTIGRAVITY_CLI`) | alias `antigravity` or `agy`; reads `ANTIGRAVITY_APP_DATA_DIR`, `ANTIGRAVITY_CLI`, `AGY_MODEL`, and `AGY_EXECUTOR_MODEL`; use `TEAMWORK_LANE_CMD` fallback when `agy` is unavailable in a remote sandbox |
| Aider | `aider [--model M] "<packet>"` | reads `AIDER_MODEL`; override with `TEAMWORK_LANE_CMD` for custom CLI flags |
| Generic (no agent runtime) | `TEAMWORK_LANE_CMD` / `LaneCommand` | a template split **without a shell**; the fallback every host has |

The template takes whole-argument placeholders - `{prompt}` `{packet}` `{log}`
`{agent}` `{model}` `{provider}` `{cwd}` `{run}` - for example
`"my-agent --task {packet} {model}"`. With no placeholder the prompt is appended
as the last argument. `LaneHost` pins the detected host; `TEAMWORK_AGENT_HOST`
does the same from the environment.

### Two-tier orchestrator host mapping

Two-tier orchestrator mode is **on by default** (`TEAMWORK_ORCHESTRATOR=two-phase`;
opt out with `TEAMWORK_ORCHESTRATOR=off` or `orchestrator disable --reason '<why>'`).
Offline discovery reads local host markers and environment variables only,
classifies discovered models into `economy`, `balanced`, and `expensive`, and picks
an available `balanced` planner and `economy` executor. It never invents a model id.
`expensive` models are never auto-selected without explicit opt-in
(`--allow-expensive`, `TEAMWORK_ALLOW_EXPENSIVE=1`, or `AllowExpensive: true`) and
auto-downgrade once `MaxExpensiveRuns` or `MaxPlannerTokenShare` is reached.

Explicit override uses `orchestrator enable [--planner <provider/model>]
[--executor <provider/model>] [--reviewer-alt <provider/model>] [--mode roles|two-phase]
[--allow-expensive] --allow-switch --reason '<who asked>'` (`--planner` and
`--executor` are optional when offline discovery finds suitable models).
Model-blind launchers such as `cursor-agent` (when `can_route_two_tier` is false)
degrade cleanly to single-phase execution instead of failing or guessing a model.

| Host | Planner tier (`balanced`) | Executor tier (`economy`) | Notes |
|---|---|---|---|
| Antigravity (`agy`) | Gemini 4 Neon / Carbon | Gemini 4 Hydrogen | alias `antigravity` or `agy`; `ANTIGRAVITY_APP_DATA_DIR`, `ANTIGRAVITY_CLI`, `AGY_MODEL`, `AGY_EXECUTOR_MODEL`; fall back to `TEAMWORK_LANE_CMD` when `agy` is absent in a remote sandbox |
| Claude Code | Sonnet (Opus only if opted in) | Haiku | `claude -p --model M` |
| OpenCode / DeepSeek | reasoning planner model | Flash / chat executor model | `opencode run --model M` |
| Pi | balanced reasoning model | fast model | pass both `--provider P` and `--model M` (`--provider` requires `--model`) |
| Codex | balanced coding model | fast coding model | `codex exec --model M` |
| Aider | balanced coding model | fast coding model | `aider [--model M] "<packet>"` via `AIDER_MODEL`; degrades to single-phase when unset |

A host that also offers its own teammate, scheduler or messaging tool does not
change this protocol: such a tool is not part of it, and no surface may require
one. The engine's lane runtime is the mechanism - `lane start` and `swarm run`
detach the host CLI - so a session with no plugin installed runs the whole team,
and a host tool that appears or disappears changes nothing. A lane always takes
its work with `task next` or `review --claim`, so the board - not a host tool -
decides who owns what.

## How a lane runs

1. **The board decides who works.** `swarm run` computes a wave from the records:
   ready tasks by priority, unclaimed reviews, free provider slots, unfinished
   assignments. A wave is a fact about the board at that moment, never a plan
   written in advance.
2. **One lane, one assignment.** A lane is one child process with its own context;
   a wave hands each idle instance one unit and fans the rest out to other idle
   instances. `LANE_WIP` still lets a lane the CEO dispatches hold two units in its
   own run - that is a different shape from a supervised wave.
3. **The wave is sized by the work.** Ready tasks and unclaimed reviews are
   weighted 1 (prose), 2 (code) and 3 (security/release/data, +1 for a bug); the
   wave runs `ceil(weight / 3)` lanes, re-measured every wave and bounded by the
   free provider slots and `LaneMax`. One prose task is one lane; a board of code
   fans out. A unit's own budget follows its profile (10/10, 16/25, 24/40 tool
   calls/minutes), so a lane is never given a deep unit's time for a prose edit.
4. **The packet is the prompt.** `Agents/<Instance>/Runs/<run>.md` names the
   assignment, the charter, the exact commands, the budget and the result contract
   (`LANE-RESULT: <ok|blocked|failed> ...`). The packet is written before the
   process starts, so it is auditable even when the lane dies.
5. **The record is the state.** `Runtime/Lanes/<run>.json` carries the pid, the
   provider lease, the budget deadline, and the outcome; `Runtime/Lanes/<run>.outcome.json`
   is written by the wrapper (`teamwork.lanerun`) with the exit status. A missing
   outcome with a dead pid reads as `lost`, never as success.
6. **The supervisor does not need to survive.** A lane keeps running when the CLI
   exits, and a later `lane reap` / `swarm run` reconciles it from the records.
7. **An unfinished assignment is retried, then left to the CEO.** `LaneAttempts`
   (default 2) bounds the retries; progress is read from the task record
   (self-check, PR, status), never from an exit code. Past the budget the claim
   stays on the board and the CEO decides.
8. **A claim with no live lane is adopted.** `pulse --commit` (or a lane that
   died) can leave a claim owned by an instance with no process behind it; the
   supervisor launches it for that instance instead of planning around it, but only
   while the attempt budget allows. That is what makes `pulse --commit` one safe
   command - the swarm is the default mode, and `--no-spawn` is the opt-out.
9. **A review becomes a lane.** When a deliverable reaches `review`, the next wave
   claims it for a Reviewer instance and starts that lane - the dynamic hand-off
   the protocol depends on.

## Packet shape that survives a bounded lane

A packet written by hand with `--prompt-file` keeps the discipline the engine
writes into every generated packet:

| Rule | Why |
|---|---|
| At most two assignments | one lane proves what fits its budget; a third unit starves the second |
| Numbered steps, each one an exact command | a lane that has to find its own command spends its budget reading |
| A tool-call budget (<= 16) and a hard minute budget | the packet states both; the profile default (10/16/24) is the fallback, not a licence to run open-ended |
| An explicit "stop and report the blocker" clause | a blocked lane reports the missing fact instead of inventing one |
| Anchor-first reading: `rg -n` for the anchor, then read +/-30 lines | never read a whole document, a whole log or the archive |

Measured: lanes given open-ended verification timed out at 30 minutes with zero
commits; the same work finished in 8 calls once the packet named the commands.

## Settings and environment

| Key | Default | Meaning |
|---|---|---|
| `LaneMinutes` / `TEAMWORK_LANE_MINUTES` | 25 | wall-clock budget per lane; the wrapper kills it and records `timeout` |
| `LaneAttempts` | 2 | attempts per assignment before the CEO is asked |
| `LaneToolBudget` | - | overrides the per-profile tool budget (10 fast / 16 standard / 24 deep) for every unit when set |
| `LanePollSeconds` / `TEAMWORK_LANE_POLL` | 2 | supervisor poll interval |
| `LaneMax` | 8 | ceiling on lanes per wave, whatever the measured complexity |
| `LaneHost` / `TEAMWORK_LANE_HOST` | detected | which host's CLI to launch |
| `LaneCommand` / `TEAMWORK_LANE_CMD` | - | launcher template, overrides the host |
| `LaneEnvAllowlist` / `TEAMWORK_LANE_ENV_ALLOWLIST` | unset | comma-separated extra environment variable names passed into child lanes |
| `Orchestrator` / `TEAMWORK_ORCHESTRATOR` | `two-phase` | `two-phase`, `roles`, or `off` dispatch mode (`off` opts out) |
| `OrchestratorMode` | `two-phase` | active orchestrator mode stored in `Settings.json` |
| `AllowExpensive` / `TEAMWORK_ALLOW_EXPENSIVE` | `false` | allow auto-selecting `expensive`-tier models when opted in (`--allow-expensive`) |
| `MaxExpensiveRuns` / `TEAMWORK_MAX_EXPENSIVE_RUNS` | unset | cap on `expensive`-tier runs before automatic downgrade |
| `MaxPlannerTokenShare` / `TEAMWORK_MAX_PLANNER_SHARE` | unset | cap on planner-tier token share before automatic downgrade |
| `AGY_EXECUTOR_MODEL` | unset | executor-tier model override for Antigravity (`agy`) |
| `AIDER_MODEL` | unset | model override for Aider (`aider`) |
| `PlanMinutes` / `TEAMWORK_PLAN_MINUTES` | 8 | wall-clock planning budget in minutes |
| `PlanToolBudget` / `TEAMWORK_PLAN_TOOL_BUDGET` | 10 | tool-call budget per planning pass |
| `MaxReplans` / `TEAMWORK_MAX_REPLANS` | 2 | replan cap before `escalated` runs on the planner tier |
| `SwarmMinutes` | 60 | swarm budget; `swarm run --minutes 0` means none |

Every lane child gets `TEAMWORK_ROOT`, `TEAMWORK_TEAM`, `TEAMWORK_LANE` and
`TEAMWORK_LANE_AGENT` (plus any variable explicitly listed in
`TEAMWORK_LANE_ENV_ALLOWLIST` / `LaneEnvAllowlist`), so an instance started from
any cwd acts on this team without leaking unrelated host variables.

## Degraded modes (still complete, just slower)

- **No launcher for the host** (operation 1/2): the same role charters are
  executed sequentially by one agent that switches hats, claiming tasks from the
  same shared queues. The evidence gates, the Reviewer separation and the ledger
  are unaffected - which is the point: the protocol does not depend on parallelism.
- **No scheduler** (operation 5): `pulse --commit` once per wake by hand (it runs
  the swarm by default; `--no-spawn` keeps the plan only), or let
  every lane self-serve with `task next` between turns. The rule "never let an
  idle lane sit while runnable work exists" is unchanged; only the automation of
  the wake-up differs.
- **No message tool** (operation 3): the mailbox is a file
  (`Agents/<Name>/Inbox.md`); writing to it is a valid message on every host.
- **A bounded host run** (`pi -p`, a CLI job): fan the lanes out as concurrent
  processes instead of persistent teammates - one Reviewer instance per lane, each
  starting from its own packet. Bounded runs cannot see each other, so the **board
  is what keeps them apart**: the CEO fans deliverables out with `pulse --commit`
  or `swarm run`, and every lane takes work with `task next` /
  `review ... --claim --by <lane>`, which is exactly why a claim is a record and
  not a handshake. Two Reviewer lanes that skip the claim will review the same
  deliverable twice.
- **No `teams` tool**: nothing is lost - a team-style tool maps onto the four
  operations the engine already implements (`lane start`, `Inbox.md`, `lane
  status`, `lane stop`).

## Host detection also drives model routing

The same detection that picks the launcher informs `model auto`: it reads the host
(pi, claude, opencode, codex, cursor, gemini, antigravity / `agy`, aider) and the model that host exposes, then
*plans* the strongest available model for the decision lanes and the economy model
for the mechanical lanes. Static automatic routing is off by default: the plan writes
nothing to pinned `Settings.json["Models"]` entries unless the user's explicit demand switches it with
`model auto --apply --allow-switch --reason '<who asked>'`. Live two-tier orchestrator
mode defaults to `two-phase` separately without rewriting pinned entries. `TEAMWORK_AGENT_HOST`
pins detection when the markers are ambiguous; on Antigravity, the markers are
`ANTIGRAVITY_APP_DATA_DIR`, `ANTIGRAVITY_CLI`, `AGY_MODEL`, and `AGY_EXECUTOR_MODEL`; on Aider, `AIDER_MODEL`. Policy: [Concurrency](Concurrency.md).

## Update the skill copy through npm

Every host reads a *copy* of this skill from its skills directory, so the copy has
to follow the published revision. Install and update it through npm, or your
host's own package command:

```sh
npm install @nidvue/teamwork          # first install
npm install @nidvue/teamwork@latest   # update to the newest published revision
```

The package ships the `tw` bundle and the companion `tw-learn` skill together,
so one update moves both. Reload the skill in the host after an update. Measured
failure this prevents: a host copy with an old `SKILL.md` and eight engine
modules missing - the engine imported `config`/`gitutil`/`records` fine from the
checkout and failed from the installed copy. The two supported hosts register the
display: `TEAMWORK_AGENT_HOST` pins detection, `teamwork ui install` registers it
once on the detected host, and `teamwork ui status` reports it without writing on
every host and exits non-zero when the host would draw nothing; no other host
installs or renders a display.

## Rules that cost us real time

- A hand-started lane needs `TEAMWORK_ROOT=<repo>/.pi/Teamwork/Teams/<Team>`
  exported; a spawned lane inherits it.
- Worktree isolation is refused on a dirty tree; lanes share the checkout and
  commit with `--paths`, so no lane sweeps a peer's uncommitted work.
- A review verdict names the revision it measured; a lane that reviewed a stale
  head is re-dispatched with the head sha and told to assert it first.
- One task, one branch: `branch start` creates the branch from the default branch
  and switches the checkout, so start it before writing and never from a lane
  branch.
- `lane stop` signals the whole process group; `lane reap` is for a lane whose
  process is already gone. Never kill a peer's lane by pid.

## Rules

1. **The engine is the constant.** `teamwork.py` (stdlib only, Python 3.11-3.13) is
   the only thing a host must be able to run. It never calls a host API; it starts
   a host CLI as a child process.
2. **State lives in git and in `.pi/`.** Nothing important lives in a host's
   private memory: a lane that dies and is respawned resumes from its packet, the
   task queue and the ledger.
3. **One voice to the user** stays true on every host: only the CEO reports.
4. **Never hard-code a host tool in a normative step**, and never fake one the
   host lacks. A missing capability is not a red line: record the adapter used and
   the degradation in the task evidence.
5. **Adding a host** means adding a launcher row (or a `LaneCommand` template)
   plus a smoke test that a lane started and reconciled - not changing the
   protocol.
