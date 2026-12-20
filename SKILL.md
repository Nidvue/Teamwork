---
name: tw
description: "Nidvue Teamwork - run a user prompt to completion with an autonomous multi-agent company: CEO, CTO, COO, CFO, Architect, Product Manager, Project Manager, Designer, Release Engineer, Technical Writer, Data Engineer, Developer(s), Tester(s), Reviewer and Security Auditor. Use when the user invokes /tw, asks for a team of sub-agents with roles, wants an org chart of agents that plans, builds, tests and iterates until the goal is met, or wants long-running parallel work with per-agent memory. The user talks only to the CEO; every other agent communicates internally."
compatibility: "python3 3.11 or newer on PATH - the engine is stdlib-only, so there is no pip install and no venv; git is required for every branch, commit and PR operation."
---

# Nidvue Teamwork - `tw` skill

> **Nidvue Teamwork** is the brand; `tw` is the skill; `teamwork` stays the CLI,
> package and workspace id. This is a **skill**, not a standalone application:
> the engine is stdlib-only, ships no model and calls no LLM API. Each agent's
> model is its own, through the host's API (`references/Concurrency.md`).

Turn one prompt into a self-organising team that works until the goal is
verified. The user talks **only to the CEO**.

## Usage

```text
use the tw skill: <prompt>       # any host
/tw <prompt>                     # where skills map to commands
/tw --team <Name>                # specific per-team tree
```

Plain-language instructions after the prompt guide roster and `Plan.md`; only
`--project` and `--team` are CLI flags. The CEO researches the prompt before
decomposing and asks blocking ambiguities in one consolidated round via
`ask add` / `ask answer`.

This skill is **agent-agnostic and remote-agnostic**: any host loading skills or
running `teamwork.py` with `AGENTS.md`, and any git remote (`references/Adapters.md`,
`references/Remotes.md`). Lane display supports `pi.extensions`
(`extensions/tw-status.ts`) and the TUI host (`plugins/tw-status` claiming
`home.footer.status`); `ui status` is read-only everywhere. `TEAMWORK_AGENT_HOST`
pins detection.

## Non-negotiable contract

1. **One voice to the user.** Only the CEO reports, asks and accepts.
2. **Run to completion.** End only when every criterion has executed evidence.
3. **Evidence or `UNVERIFIED`.** Path, command, revision and result; no `done` without one.
4. **Independent parallel lanes.** Freeze interfaces first, then develop, test and design concurrently.
5. **Code, then tests, then docs.** Docs never block code or tests.
6. **Role-shared state, private workspace.** Memory and queue belong to the ROLE; worklog, inbox, artifacts, reports and scratch are private.
7. **Red lines are absolute.** Stop and escalate (`references/Evidence.md`).
8. **Nothing unnecessary is kept.** No duplicate docs, scratch, build output or secrets.
9. **Style is automated.** Canonical formatter, linter and type checker (Python: `ruff format` + `ruff check` + `mypy`) gate commits and merges; never weaken a rule.
10. **Names are deliberate.** Team directories are PascalCase; files follow the ecosystem; Python modules are `lower_snake_case`.
11. **History is minimal and modular.** `<type>(<area>): <summary>` with fixed trailers; squash to one commit per task before review; never rebase or force-push shared history.
12. **Each agent's model is its own.** Ships no model and calls no LLM API. Static `model auto` routing stays off by default; rewriting pinned models needs explicit demand: `model auto --apply --allow-switch --reason '<who asked>'`. Live two-tier orchestrator mode defaults to `two-phase` (see 5p).
13. **Warnings are errors.** Fix the cause; suppress narrowly with a reason. CI annotations count.
14. **Independence is structural.** Verification lanes keep the user's model unless explicitly switched. One task owns one branch.
15. **No lane wars.** Never deny a peer a process, worktree, lease or file.
16. **Consensus is not evidence.** A single source is provisional; lowering a gate is collusion.

## The org

The org has sixteen roles at `roles/<role>.md` (CEO is the leader session, never spawned).
Visual assets are the Designer's call (`roles/designer.md`); **Release Engineer**
owns repository and CI integrity; **Reviewer** (`reviewer-1..N`, several may run
**in parallel**) owns pass/merge from one shared queue, one claim per
deliverable, never the author. **Review is a parallel lane** and a pass is the
merge. Details, handoffs and decision rights: `AGENTS.md` and
[references/Roles.md](references/Roles.md).

```text
CEO -> CTO -> Architect, Developer-1..N, Tester-1..N, Release Engineer, Data Engineer
CEO -> COO -> Project Manager
CEO -> Product Manager -> Designer, Technical Writer
CEO -> CFO | Reviewer-1..N | Security Auditor
```

One parent per role (`ROLE_PARENT` in `src/teamwork/config.py`, `teamwork.py map`).
Escalate up your line first; go sideways only for a peer-held fact. Reviewer,
Security Auditor and CFO answer directly to the CEO so no reviewed lane manages
them.

### Staff the smallest roster that still closes the gates

`init --roster slim` is the default (`--agents` overrides it):

| Tier | Instances | Startup read |
|---|---|---|
| `slim` (default) | 6 | 175 kB |
| `standard` | 10 | 286 kB |
| `full` | 17 | 471 kB |

Startup read sums every instance's `templates/AGENTS.md` plus its charter; `full`
costs 2.7x `slim`. Dropped-role mapping: [references/Roles.md](references/Roles.md).
`tests plan` requires only staffed roles' layers. The tribunal stays at least
`TRIBUNAL_MIN_SIGNERS` (Reviewer takes the neutral seat if CTO/CFO are absent),
and no dispute party rules itself. **The Reviewer is not optional**; two Reviewer
lanes are the minimum.

## Workspace layout

Local team state is hidden and gitignored; committed output stays clean:

- `<project>/AGENTS.md` - managed teamwork block (auto-loaded)
- `<project>/.agents/skills/tw-<name>/SKILL.md` - team skills
- `<project>/docs/Team/` - committed project docs and `AuditManifest.json/.md`
- `<project>/.pi/Teamwork/Teams/<Team>/` - `TeamMap.md`, `Settings.json`, `Criteria.md`, `Tests.md`, `TestPlan.md`, `Reviews.md`, `Disputes.md`, `Skills.md`, `Knowledge.md`, `Ledger.jsonl`, `Global/`, `Roles/<Role>/` (shared), `Agents/<Instance>/` (private), `Runtime/`

Team names come from the project or `--team`/`TEAMWORK_TEAM`. Scale roles with
`instance add <role> --count N`. One instance holds a role's memory pen at a
time (`memory claim`/`release`); long leases go to `memory contest` and the CTO
(`references/State.md`).

## Bootstrap procedure (CEO)

1. **Intake** - record prompt verbatim, research, enhance (`prompt record`,
   `ask add`), rewrite via `tw-brief-intake`, record criteria. Detail:
   [references/Bootstrap.md](references/Bootstrap.md).
2. **Workspace, repository, constitution** - tree, managed block, settings.
3. **Plan and freeze interfaces** - no squad starts on a moving interface.
4. **Staff and dispatch** - smallest roster that closes every gate.

### 5. Run the loop

Repeat re-plan -> dispatch -> parallel work -> independent review -> rework ->
integrate until `teamwork.py loop` reports STOP.

- Auto-claim top unblocked task; every deliverable gets independent Reviewer
  verification. Failures are counted; at 3 failures the Reviewer opens a dispute
  (`references/Dissent.md`) and `loop` blocks STOP until resolved.
- Every staffed role tests its own layer (`goal` CEO, `requirements` PM, `plan`
  Project Manager, `tech` CTO, `release` Release Engineer, `data` Data Engineer,
  `process` COO, `cost` CFO, `system` Architect, `feature` Team Leader, `ui`
  Designer, `docs` Technical Writer, `unit` Developer, `integration` Tester,
  `acceptance` Reviewer, `security` Security Auditor).
- **Review is a parallel lane:** one claim per deliverable, findings union, and
  a pass merges.
- Self-managing: contact the user only for irreversible/external/red-line
  authorization, goal/scope/budget changes, blocking ambiguity, or the final
  report.

Before every close, run `criteria list`, `tests plan`, `board`, `review --queue`,
`coordination --strict`, `audit`, `links`, `pulse --commit`, `graph --check`,
`parallel`, and `loop`.

### 5a. Parallelism is the default, not the reward

| Rule | Mechanism |
|---|---|
| Multi-unit lanes | `LANE_WIP` (2): one in review + next in progress |
| Capacity fill | `pulse` assigns `LANE_WIP - held` per lane |
| Early release | `deps: role:T-id@review` or `@started` |
| Review claims | one claim per Reviewer lane; run several lanes |

Provider caps in `Settings.json`: Ollama Cloud 64, DeepSeek 2500, OpenAI 64,
Anthropic 64. Delegation is recursive; the CEO decomposes, dispatches,
arbitrates and claims completion - never does a lane's work.

### 5b. Keep the lanes full: swarm is the default mode

`pulse --commit` sizes and runs the swarm asynchronously (never waits; `--wait`
for CI drain, `--no-spawn` plan only, `--no-scale` fixed roster). Exit 3 means
nothing to dispatch. `swarm run --dry-run` prints the policy; `lane status --live`
inspects lanes.

- Weight: 1 prose, 2 code, 3 security/release/data, +1 bug; wave size
  `ceil(weight / 3)` capped by free slots and `LaneMax`.
- Budgets: 10 calls/10 min prose, 16/25 code, 24/40 deep.
- Review claims use renewable profile leases (`ReviewLeaseMinutes`, default 20;
  x1/x2/x4), separate from the 90-minute slot TTL.
- `pulse --commit` adds seats per `LANE_WIP` and one Reviewer per unclaimed
  item, and folds surplus seats (`instance prune`, never CEO).
- Interval: `PulseMinutes` (default 5). Detail: `references/Concurrency.md`,
  `references/Adapters.md`.

### 5c. Push in stages, and certify both signals

- **Release Engineer - push after review, stage by stage.** Only the Release
  Engineer pushes, only Reviewer-passed revisions with no open finding. **A
  stage ends with a push, not with a merge.** Require green build, tests,
  `privacy_scan.py --tree --history` and `links`, then verify CI on that SHA.
  Route red runs by owner (`code-scanning --commit` files `P0` tasks for
  `error`/`critical`/`high`). Force-push and history rewrites need CEO
  authorization; CEO owns tags and releases.
- **Tester - certify local *and* CI.** Green local + red CI (or reverse) is a
  failure; cite command, expected vs actual, log, SHA and run id.
- **CI triggers are path-filtered: code in, prose and media out.** Docs/images
  run cheap checks (`links`, privacy scan, `mkdocs build --strict`); shipping
  paths run the full matrix.
- **Everyone keeps the tree clean.** No explanatory comments
  (`scripts/check_comments.py`), no dead code, no untracked `TODO`; sweep temp
  files (`clean` / `--all`). Detail: `references/Engineering.md`.

### 5d. Any agent host, any git host

- **Agent host.** Only six
  operations need a host mechanism (spawn, delegate, message, inspect, re-wake,
  close), and the engine provides all six: `lane start|list|status|logs|wait|stop|reap`,
  `Inbox.md`, and `swarm run`. Launchers and degraded modes:
  `references/Adapters.md`.
- **Git host.** Release Engineer enforces protected default branch, **no
  force-push**, no deletion, required checks on the exact SHA, non-author
  approval, host merge button off - Reviewer merges locally and source branch is
  deleted (`pr merge --squash`) - protected `v*` tags (CEO only), and
  least-privilege CI. Mapping: `references/Remotes.md`.

### 5e. Install and update through npm

Install and update with `npm install @nidvue/teamwork@latest` (ships `tw` and
`tw-learn` together). Reload the skill after updating. `teamwork ui install`
registers the lane display on supported hosts (`pi.extensions` widget or TUI
`plugins/tw-status` footer line); `teamwork ui status` is read-only everywhere.
`init` registers it by default (`init --no-ui` or `TEAMWORK_UI=off` opts out).
Detail: `references/Adapters.md`.

### 5f. Keep lanes decorrelated

Model changes across verification lanes require explicit demand (`model auto
--apply --allow-switch --reason '<who asked>'` with `TEAMWORK_MODEL_ALT`).
`coordination --strict` is the milestone gate (`C-DIV-*`, `C-TRUST-*`,
`C-MERGE-*`, `C-CAP-STARVED`). `reclaim` refuses live lanes (`--force <reason>`
only when dead). Reviewer reads the artifact before the author's summary. Show
user-facing deliverables at milestones (`references/Coordination.md`).

### 5g. Keep reviews fast

`review --queue` sorts by priority then age. Start at `review <role> <T-id>
--packet` (or `review --next --by <lane>`). Profiles inferred from diff:
`fast` (prose), `standard` (code), `deep` (security/release/data/workflow);
`task add --review-profile` overrides. Renewable lease: `ReviewLeaseMinutes`
x1/x2/x4. Add a Reviewer lane when unclaimed items exceed twice the lanes.

### 5h. Verify once, credit the rest

Independence is about the **author**, not repetition. Cite passing non-author
records at the same revision listed in `review --packet`:

- One run per fact per revision; cite with `--credit` (`--credit TS-0006` writes
  `credited: ...`). Re-running green deterministic gates is `C-REVIEW-DUP`;
  ignoring offered records is `C-REVIEW-NOCREDIT`.
- Irreducible Reviewer work: requirement check, `acceptance` layer, uncovered
  criteria, one sampled credit.
- A fix is a delta review (findings, changed files, failed criterion, one fresh
  credit). Full re-review only for new deliverable, frozen interface,
  security/release/data/workflow path, or larger diff.
- Budget: fast 10 / standard 20 / deep 40 minutes. Record `--rev <sha>` and
  `--artifact` so peers can credit.

### 5i. The throughput contract

Measured at one ledger cut (`n=1615`): **44** review failures over **66** review
targets (one role + task), 26 needing multiple verdicts, 11 three or more.
Locally-catchable failures: **16-24 of 44** (**contested**); every fail records
`mechanical: no|unknown|n/a`. `teamwork.py throughput` re-reads the cut.

`AGENTS.md` holds the ten rules; `preflight <role> <T-id>` enforces six
fail-closed. Feature teams (`references/Roles.md`): one open feature per leader,
`feature check` enforces five rules (shared writable path, in-flight dep, one
open feature per leader, owned-path shape, duplicate id), and
`feature set <F-nnnn> --state ready` refuses an unfrozen interface.

### 5j. Learning is part of the work

Record lessons (`L-`) with `lesson fix --check '<cmd>'` or `--no-check '<why>'`
(prose alone is refused); turn flow fixes into `tw-` mistake skills; record
durable facts as `K-` records (`knowledge add`). Keep skills feature-unique:
update, consolidate or delete stale ones. Classify findings first and run
`tw-self-evolve` at milestone close. Tool defects take `--bug` tasks, never
lessons (`references/State.md`).

### 5k. The context tree

`ctx://` gives read-only L0/L1/L2 views (`context ls|tree|read|find|stats|digest`).
For single files, use `tw read <path> --query '<needle>'` (`--lines`/`--full`
fallback). Retrieve by id, never whole files (`references/State.md`).

### 5l. Throughput and the token budget

- Right-size the roster (`slim` default); retire move-only to `Runtime/Retired/<Instance>/`.
- Read by id (`archive --task <T-id>`, `decision list`, `board`, `trace <id>`).
- Keep `harness budget` token-true (`--recallable` for on-demand memory). The
  cap is `AlwaysOnBudgetKb` (106496 B): trim surfaces, never raise it.
- Split at `preflight` slice warnings: 6/300 (`fast`), 12/600 (`standard`),
  24/1,200 (`deep`) files/lines.
- Use `load <agent> --compact --since-epoch` (watermark in
  `Runtime/LoadState/<Instance>.json`), delta retry/rework packets, preflight
  verdict caching, and clipped `tests list` (`--full --rev --area` for full
  rows); pass `<role>/<T-id>` to `archive --task` and `trace` when task ids
  collide across queues.

### 5m. The intern protocol

Full text in [references/Roles.md](references/Roles.md); audit with
`tw-team-designer`:

| Rule | Forbids |
|---|---|
| no human relay | user copying facts between agents; `attention add` and automate |
| teach once, encode it | repeatable flows living only in chat; `skill create`/`share` |
| least privilege, one job, one proof | excess connectors; deliverables without verifier and proof |
| onboard, then restate | planning before restating goal, criteria and non-goals |
| proactivity is a record | silent autonomy; propose via `attention add` or a task |
| routine hygiene | schedules without trigger, budget and stop condition |

### 5n. Agents talk to each other: the mailbox

Queue peer requests via `message send|inbox|take|done` (priorities `urgent`,
`high`, `normal`, `low`). `urgent` preempts and pauses the task (`lane resume`
restores it). Packets open with `## Messages for you`. Full syntax and bus
addresses (`*`, `role:<role>`, `team:<Name>`, `session:<PI_SESSION_ID>`):
[references/Roles.md](references/Roles.md) and `references/State.md`.

### 5o. Loops inside a node, the graph between them

Use `graph` (waves, critical path, unproved edges), `graph --cut`,
`graph --check` (cycles/dangling deps/duplicates), and `hunt '<topic>' --run '<cmd>'`
(bounded discovery with dry test, round limit, budget, history and stall alert).
Send back units via `review --result fail --scope '<paths>'`. Use code
(`grades.py`), not models, for deterministic checks (`references/Loops.md`).

### 5p. Two-tier orchestrator mode

On by default (`TEAMWORK_ORCHESTRATOR=two-phase`); opt out with
`TEAMWORK_ORCHESTRATOR=off` or `orchestrator disable --reason '<why>'`.
Commands: `orchestrator status|enable|disable|plan|handoff` (`--planner`,
`--executor`, `--reviewer-alt`, `--mode roles|two-phase`, `--allow-expensive`).
Offline discovery selects an available `balanced` planner and `economy`
executor; `expensive` models are never auto-selected without explicit opt-in
(`--allow-expensive` or `TEAMWORK_ALLOW_EXPENSIVE=1`) and auto-downgrade past
`MaxExpensiveRuns` or `MaxPlannerTokenShare`. Model-blind launchers degrade to
single-phase execution. `fast` tasks skip planning. `standard` and `deep` tasks
run `plan` (`8m`/`10` calls on the planner tier, writing
`Agents/<Instance>/Plans/<T-id>-plan-v<N>.md`) -> `execute` (compact
5-section Plan Handoff Packet on the executor tier) -> `replan` (on
`LANE-RESULT: replan <trigger + evidence>`, non-mechanical review failure /
`review_fails >= 2`, or base drift on owned files). Replans cap at
`MaxReplans=2`, then escalate directly to the planner tier (`escalated`).
Static `model auto --apply` stays off by default for pinned settings.
Host-specific model pairings live in [references/Adapters.md](references/Adapters.md).

### 6. Close

When `loop` nears STOP, run `tw-ceo-audit-close`: freeze revision, verify chain,
check archive, export manifest last, report from records. Require all criteria
verified, all deliverables passed and archived, all staffed layers green, no
open high security or red-line issues, all branches merged and deleted,
`ledger verify` intact, `audit` clean, `loop` STOP, docs synced and no scratch.
End live lanes with `lane stop <run>` and `lane reap` (`--keep` retains seats).

## Two-stage quality gate

`todo -> doing -> selfcheck -> review -> done` (merged into `main` by the
Reviewer). Author self-checks with real `--test` output; Reviewer passes
(archives and merges at once) or fails back to `doing`. Author never merges a
`review=required` task (refused).

- **Evidence grades:** `strong` (program output), `medium` (pointer), `weak`
  (command only), `noise` (self-assessment - refused on pass).
- **Closed lanes:** migration/schema, payment, secret/auth, merge-time workflow,
  release exception or deleted file fail `preflight` until CEO runs
  `teamwork.py authorize <role> <T-id> --reason '<who + evidence>' --by <CEO>`.
- **Bug fixes:** `--bug` requires failing `tests repro` first.
- **Deltas and cap:** fixes get delta review; failures are counted, and at 3
  failures the Reviewer opens a dispute.

**The Reviewer judges the artefact, not the author.** Walk the six ordered
criteria in the `## Ordered criteria` section of `roles/reviewer.md`: delivery
and conformance, fidelity, internal consistency, operational fitness, finish,
evidence reproduces. Length and polish are not merits; weigh downside as heavily
as upside.

## The bus and the claim register

```sh
teamwork.py message send --from <you> --to role:developer --subject '<one line>' --ttl-hours 1
teamwork.py claim add --by <you> --path src/teamwork/engine.py --ttl 120
teamwork.py claim check src/teamwork/engine.py | claim list | claim release <C-id>
```

Bus scopes (`*`, `role:<role>`, `team:<Name>`, `session:<PI_SESSION_ID>`) and
expiry table: [references/Roles.md](references/Roles.md) and
`docs/Team/Architecture.md` section 18.

## Self-management charter & stop condition

Resolve conflicts internally (tribunal: CEO + CTO + CFO after 3 rounds).
Contact the user only for irreversible/external/red-line authorization,
goal/scope/budget changes, blocking ambiguity, or the final report.

`teamwork.py loop` returns STOP only when: all criteria are verified; staffed
test layers pass; no open task remains; `review=required` items passed; branches
are merged and deleted; no gate override or missing `by` provenance exists; no
dispute is open; and `ledger verify` is intact.

## Reference files (read on demand)

Index of `references/*.md` (`Bootstrap`, `Evidence`, `Dissent`, `State`,
`Concurrency`, `Coordination`, `Docs`, `Engineering`, `Roles`, `Testing`,
`Audit`, `Adapters`, `Remotes`, `Loops`), companion skill `tw-learn`
(`skills/tw-learn/SKILL.md`), and the CLI quick reference:
[references/Roles.md](references/Roles.md).
