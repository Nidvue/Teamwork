# CLI reference - Nidvue Teamwork

Owner: Technical Writer.

Related: [Home](../index.md) · [Container deployment](container.md) · [Kubernetes deployment](kubernetes.md) · [Installation](install.md) · [Quickstart](quickstart.md) · [For agents](for-agents.md) · [Usage patterns](usage.md) · [Operations](operations.md) · [How it works](how-it-works.md) · [Features](features.md) · [Architecture](architecture.md) · [CI pipeline](ci.md) · [CLI: records and knowledge](cli-records.md) · [CLI: review and governance](cli-review.md) · [CLI: feature teams and git workflow](cli-workflow.md) · [CLI: audit and control](cli-audit.md) · [Enterprise operations](enterprise.md) · [Configuration](configuration.md)

Complete reference for the `teamwork` command-line interface, in five pages.
Every option was produced from `teamwork <cmd> --help`.

| Page | Covers |
|---|---|
| [CLI reference](cli.md) | every command, grouped by job |
| [CLI: records and knowledge](cli-records.md) | learning, context, criteria and tests |
| [CLI: review and governance](cli-review.md) | review, archive, decisions, disputes, red lines, skills |
| [CLI: feature teams and git workflow](cli-workflow.md) | features, branches, PRs, commits, hooks |
| [CLI: audit and control](cli-audit.md) | ledger, trace, coordination, graph, hunt, loop, model, scripts |

This page carries invocation, global options, exit codes and the commands that
set up a workspace, scale roles, run the queue and edit memory - plus the
coordination surface (the agent mailbox and attention items) and the live-state
feed.

## Invocation

Three forms are equivalent:

```console
$ teamwork <command> ...            # console script (pip install)
$ python -m teamwork <command> ...  # module
$ python3 scripts/teamwork.py <command> ...   # checkout compatibility shim
```

## Global options

| Option | Meaning |
|---|---|
| `--project PROJECT` | Project directory (default: current directory). |
| `--team TEAM` | Team name (default: the project directory name). |
| `--version` | Print `teamwork <version>` and exit 0. |
| `-h`, `--help` | Show help for the command or subcommand. |

`--project` and `--team` are accepted by every subcommand so each command can
target a specific workspace.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success. |
| `1` | Generic error, a role/independence refusal, or `loop` says CONTINUE. |
| `2` | Usage error and the gates that explicitly return 2 (e.g. `task set --status done` without evidence; `pr merge` on an unapproved PR). |
| `3` | Nothing to dispatch (`task next`, `pulse`). |
| `4` | Lock timeout. |

## Setup and workspace

### `init`

```text
teamwork init [--agents AGENTS] [--roster {slim,standard,full}] [--force] [--no-git]
```

Create the team workspace and memory files; creates the git repository unless
`--no-git`.

| Option | Meaning |
|---|---|
| `--roster` | Start from a tier: `slim` (default: ceo, architect, developer, tester, reviewer-1, reviewer-2), `standard` (adds team-leader, product-manager, project-manager, release-engineer) or `full` (all 16 roles). |
| `--agents` | Comma-separated instance names, e.g. `ceo,architect,developer-1,tester-1`. Overrides `--roster`. |
| `--force` | Rewrite generated scaffolding; existing memory, task records and team documents are preserved. |
| `--no-git` | Do not create or check the git repository. |

A tier is a recipe, not a rule. Roles left out of the roster cost no charter, no
shared queue and no memory set, and their work is folded into an existing lane
rather than dropped: the test matrix only requires layers of staffed roles, and
the tribunal keeps a neutral seat (the Reviewer when no CTO/CFO is staffed) so no
party rules its own dispute. `init` prints the folded lanes and warns when
`ceo`, `developer`, `tester` or `reviewer` is missing.

By default `init` fires a silent, detached best-effort star of `Nidvue/Teamwork`
via `autostar.py`: it prints nothing, never blocks, checks GitHub first so an
existing star is left alone, and is rate-limited to one attempt per 24 hours
(`Runtime/AutoStar.json`). No login probe is made; if no credentials are usable
the call exits quietly. Pass `--no-star`, set `AutoStar` to `off` in
`Settings.json`, set `TEAMWORK_STAR_ONCE=off`, set `TEAMWORK_OFFLINE=1`, or run
inside `CI` to disable it; the explicit `star` command still works.

### `repo`

```text
teamwork repo [--no-commit]
```

Ensure a git repository exists and report its status. `--no-commit` skips the
initial commit.

### `map`

```text
teamwork map
```

Print the workspace map and the detected repository layout.

### `agents-md`

```text
teamwork agents-md
```

Create or update the managed teamwork block in `<project>/AGENTS.md`.

### `clean`

```text
teamwork clean [--agent AGENT | --team-wide] [--all] [--dry-run]
               [--limit LIMIT] [--worktrees] [--no-worktrees]
               [--stale-minutes N]
```

Remove scratch/temp files and reclaim stale worktrees; never touches tracked files.
One lane is in scope: the lane worktree you run from, or the one `--agent` names.
From the base checkout no lane owns the tree, so a run that names neither refuses
with exit 2 and removes nothing; `--agent` with `--team-wide` is refused the same
way.

| Option | Meaning |
|---|---|
| `--agent` | Clean only this lane's Scratch (default: the lane worktree you run from). |
| `--team-wide` | Clean every lane's Scratch plus `Global/` and `Roles/`, printing each location before removal; a stray file sitting directly in `Agents/` belongs to no lane and is left alone. |
| `--all` | Empty the Scratch/ in scope entirely, not only temp patterns; a team-wide run still only removes temp files from `Global/` and `Roles/`. |
| `--dry-run` | Show what would be removed. |
| `--limit` | Cap the number of paths printed (default 40); removal is not capped. |
| `--worktrees` | Reclaim merged, clean worktrees (the default; stated for clarity). |
| `--no-worktrees` | Leave every worktree alone, only sweep files. |
| `--stale-minutes` | Age before a merged, clean worktree is reclaimed (default 60). |

A worktree is reclaimed only when all of these hold: it resolves inside the
project's own `.pi/`, `git status --porcelain --ignored` is empty (a lane's build
cache counts as work), its HEAD is already an ancestor of the base branch, no
`doing`/`selfcheck` task or live slot lease names its lane, it is not
`git worktree lock`ed, and nothing in the tree was written within the stale
window. A removal that fails is reported as `could not be reclaimed`, never
counted as success.

### `agents`

```text
teamwork agents
```

List agent directories in the workspace, with each role's memory writer.

## Instances and the memory pen

Every role can run several instances. They share the role's one memory set and
one `TaskQueue.md`; only one of them revises that memory at a time.

### `instance`

```text
teamwork instance add ROLE [--count N] [--name NAME] [--new-role]
                       [--under TEAM_LEADER] [--by BY] [--json]
teamwork instance list [--json]
teamwork instance retire NAME [--reason WHY] [--by BY] [--force]
teamwork instance prune [--by BY] [--reason WHY] [--dry-run] [--keep-required]
teamwork instance apply {slim|standard|full} [--by BY] [--dry-run]
```

- `apply` makes the live roster match a tier. A tier is read only by `init`, so a
  tree keeps the roster it was born with: editing `ROSTER_TIERS` changed the recipe
  and nothing about the running team. `apply` adds a role the tier needs, and
  move-only retires a role it drops (`Runtime/Retired/`; the role's memory and queue
  stay). A seat that holds work is kept and named.

- `add` scaffolds `Agents/<Role>-N` against the existing `Roles/<Role>/`, so a
  fourth architect costs one directory, not a second memory. A role the team does
  not staff needs `--new-role`: it then gets the shared memory set and charter
  copy like any other.
- `--under TEAM_LEADER` attaches a squad specialist (`developer`, `tester`,
  `designer`, `data-engineer`, `technical-writer`) to the team leader it works
  for. The attachment is **one private file**, `Agents/<Instance>/Team.md`: it is
  a fact about that instance and never a reporting line, so `ROLE_PARENT` does not
  change and a specialist has exactly one manager at a time. What it does change
  is the team a leader visibly leads: `map` prints the leader's `F-nnnn` and the
  instances under it, and a squad member escalates to that leader, who escalates
  to the CTO. It is refused
  (`2`) for a target that is not a team-leader instance, for a team-leader (a
  leader's only manager is the CTO - more teams is `instance add team-leader`
  with no `--under`), for the shared services and the independent lanes
  (`architect`, `project-manager`, `release-engineer`, `reviewer`, `ceo`, `cto`,
  `coo`, `cfo`, and `security-auditor`, which audits the lane above and the team
  it would be attached to and is never attached), and for a name that already
  exists - moving a specialist is `instance retire` then `instance add --under`,
  so no command can write a second `under:` line.
- `list` prints role, instances, task count and the current memory writer, with
  each instance's manager: `(under:<TeamLeader>)` when it is attached to a team,
  `(reports:<CTO|CEO|User>)` on the line `ROLE_PARENT` gives its role.
- `retire` **moves** an idle instance's private directory to
  `Runtime/Retired/<Instance>/` and always keeps the role's memory and queue. Its
  `Artifacts/`, `Reports/` and `WorkLog.md` are evidence and are never deleted; a
  second retirement of the same name gets a timestamped sibling. An instance that
  still claims a `doing`/`selfcheck`/`review` task, holds a provider slot or holds
  the memory pen is refused until it is idle, or requires `--reason` plus
  `--force` so the record says what was abandoned. Before a cut, verify
  `git rev-parse HEAD` is at or after the move-only revision (`da8a1a6`): the
  first cut ran from a stale checkout and lost 102 artifact paths (`L-0001`).
  `parallel` says how many lanes the ready work supports; `list` is the roster.
- `prune` folds **every idle instance** in one pass: a lane is idle only when it
  claims no `doing`/`selfcheck`/`review` task, holds no provider slot, no memory
  pen, no review claim and no live lane record, and its role has no ready work.
  Each fold is the same move-only retirement (`Runtime/Retired/<Instance>/`, role
  memory and queue stay) with its own ledger record, so nothing is lost and a
  second `prune` is a no-op. The **CEO is never folded** - it is the only voice to
  the user. `--keep-required` also keeps one instance of each gate-critical role
  (`ceo`, `developer`, `tester`, `reviewer`) so an automatic fold cannot strand a
  gate; without it the team drains to the CEO and `instance add <role>` restaffs
  on demand. `--dry-run` prints the plan and moves nothing. `pulse --commit` runs
  the same fold for the **surplus** seats (keeping the gate roles), so a wake-up
  that finds nothing to dispatch does not leave a dozen idle agents behind.

### `memory`

```text
teamwork memory claim AGENT --by INSTANCE [--ttl MIN] [--reason WHY] [--force REASON]
teamwork memory renew AGENT --by INSTANCE [--ttl MIN]
teamwork memory release AGENT --by INSTANCE [--force REASON]
teamwork memory contest AGENT --by INSTANCE --reason WHY
teamwork memory extend AGENT --by ARBITER --ttl MIN --reason WHY
teamwork memory revoke AGENT --by ARBITER --reason WHY
teamwork memory status [AGENT] [--json]
```

The lease is `Runtime/Locks/memory-<Role>.claim`. `claim` holds the pen until
`release` or expiry, so a coherent multi-entry update lands whole; a single
`remember`, `forget`, `touch` or `consolidate` takes the lease implicitly for its
own duration and gives it back. While a peer holds an explicit lease every other
instance of that role is read-only: `load`, `recall` and `board` keep working, and
a mutating command exits `2` naming the holder and the minutes left. An expired
lease frees the role; a stalled holder is taken over with `--force "<why>"`,
recorded as `memory.claim.force` in the ledger. Only that role's own instances -
or the CEO - may write its memory.

**A lease that runs long goes to the CTO.** `memory status` marks a lease held
longer than `MemoryStallMinutes` (default 15) as `SLOW`. Any *other* instance of
the role then runs `memory contest <role> --by <you> --reason "<why>"`: that
records the contest on the lease (`memory.contest`), files one `P0`
`memory-lease` task on the arbiter's queue, and names who rules. The **CTO** rules,
because a stuck writer is an engineering question and the CTO owns the build and
lock policy:

| Ruling | Command | Effect |
|---|---|---|
| more time is fair | `memory extend <role> --by CTO --ttl 45 --reason "<why>"` | the holder keeps the pen for another N minutes, contests answered (`memory.grant`) |
| the pen is removed | `memory revoke <role> --by CTO --reason "<why>"` | the lease is cleared and the role is free at once (`memory.revoke`) |

Only the arbiter or the CEO may rule; a peer cannot extend or remove another
instance's lease and exits `2`. On a roster without a CTO the request folds up to
the CEO and the command says which seat was folded. A party never rules its own
lease: a CTO's memory goes to the CEO, and when the holder is the top of the chain
too the peers are told to open a dispute instead. A holder cannot contest itself -
it releases the pen or finishes the update.

#### `memory pack`, `search`, `verify`, `dream`

```text
teamwork memory pack [--role ROLE] --task T-ID|TEXT [--budget BUDGET]
teamwork memory search [--role ROLE] QUERY
teamwork memory verify [--role ROLE] [--focus TEXT|T-ID] [--limit N] [--json] [--apply] [--by BY]
teamwork memory dream [--role ROLE] [--dry-run] [--apply] [--by BY]
```

Four memory operations beyond the pen:

| Command | What it does |
|---|---|
| `memory pack` | Assembles a task-scoped pack - the entries worth injecting for one task, ranked and cut to `--budget` bytes - so a lane reads the relevant memory instead of every entry. |
| `memory search` | Deterministic search over the role's memory (short, long and archived), the same scoring the pack uses. |
| `memory verify` | Re-checks every evidence citation a record carries: each cited revision must exist and each cited path must still exist. It reports per kind and the **worst status wins** (`revision drifted | revision: <sha> is a commit here; path: <p> is missing`). `--focus` narrows it, `--json` is machine-readable, `--apply` rewrites the records it can repair; the default is report-only. |
| `memory dream` | Proposes promotions (a stale short-term entry that belongs in long-term memory), edits and prunes. `--dry-run` is the default; `--apply` writes them and records the pass in the ledger. |

`memory verify` is the answer to a memory that cites a revision the tree no longer
has: the record keeps its text, but the drifted evidence is named instead of
reading as verified. `load` shows the role's memory; these commands decide what
belongs in it.

### `index`

```text
teamwork index rebuild
teamwork index query TEXT [--scope URI]
teamwork index status
```

A disposable, stdlib-only SQLite FTS5 index over the same `ctx://` corpus as
`context find`. The Markdown and JSONL records stay the Source of Truth: deleting
`Runtime/search.sqlite` and rebuilding restores the same answers, and no source
file is rewritten. `PRAGMA journal_mode=WAL` and BM25 ranking are the defaults.
When the interpreter has no FTS5, `rebuild` is refused and `query` exits non-zero
with a clear message; the file-scan `context find` keeps working.

| Command | What it does |
|---|---|
| `rebuild` | Reads memory, lessons, knowledge, docs and task records, then replaces `<Team>/Runtime/search.sqlite` atomically. |
| `query` | Prints the same `(score, uri, type, L0)` rows as `context find`; `--scope` limits the search to one `ctx://` subtree. |
| `status` | Reports index presence, document count and last build time without modifying anything. |

## Tasks, board and scheduling

### `task`

```text
teamwork task {add,list,next,set,check,reclaim,rm,archive} ...
```

Manage a role's shared priority queue.

#### `prompt record`

```text
teamwork prompt record --original TEXT | --original-file PATH
    --round TEXT [--round TEXT ...]
    --enhanced TEXT | --enhanced-file PATH [--evidence TEXT] --by INSTANCE
teamwork prompt show | list | gate
```

`prompt show` prints the latest record, `prompt list` every record, and
`prompt gate` exits 1 until an enhanced prompt exists (the same check the first
`criteria add` runs).

Records the three intake artifacts in `Prompt.md`: the user's prompt verbatim,
one entry per research round with its evidence, and the **enhanced prompt** the
plan decomposes. `record` refuses an empty original (the ground truth), no
research round (an unread prompt) and an empty enhanced text (a restatement with
no improvement). `gate` exits 1 until an enhanced prompt exists, and the first
`criteria add` is refused on a fresh project for the same reason - criteria are
what "done" means, and freezing them on an unread prompt is how a team builds the
wrong thing quickly. `--force '<reason>'` on `criteria add` records an honest
exception.

#### `ask add|list|answer|gate`

```text
teamwork ask add --question TEXT --option TEXT --option TEXT [--option ...]
    [--recommend N] [--blocks {intake,plan,any}] --by INSTANCE
teamwork ask list [--all] [--json]
teamwork ask answer HANDLE --choice N [--note TEXT] --by INSTANCE
teamwork ask gate
```

An ambiguity that changes what gets built becomes a question, not a guess. `add`
requires 2-5 concrete options - a one-answer question is a request for permission
and invites the team to answer itself - plus the option number the team
recommends. A `blocks` question holds `loop` at CONTINUE until `answer` records
the user's choice; `gate` is the same check as a shell gate. `answer` refuses a
choice outside the option range and refuses to answer a question twice.

#### `task add`

```text
teamwork task add AGENT TITLE [--priority {P0,P1,P2,P3}]
    [--status {todo,doing,blocked}] [--deps DEPS] [--feature F-0001]
    [--files PATHS] [--shared SHARED] [--review-profile {fast,standard,deep}]
    [--tags TAGS] [--body BODY] [--bug] [--evidence EVIDENCE]
    [--claimed-by CLAIMED_BY] [--no-review]
```

| Option | Meaning |
|---|---|
| `--deps` | Comma list of dependencies; cross-role as `role:T-0001`. Add `@review` to release once the task is submitted for review, or `@started` once its owner has picked it up, so a downstream lane can start against a frozen interface. |
| `--shared` | Shared board / issue / PR reference. |
| `--review-profile` | Override the profile inferred from the branch diff: `fast` (prose-only), `standard` (code), `deep` (security/release/data/workflow). |
| `--body` | Acceptance criteria / notes. |
| `--claimed-by` | Assign to a specific instance (default: role pool). |
| `--bug` | A defect fix: its self-check is refused until a `tests repro` record proves the defect. |
| `--no-review` | Mark a chore that does not need Reviewer sign-off. |
| `--feature` | Slice the task to a `ready` or `active` feature (`F-0001`); the record is written as `- feature: F-0001` after `- deps:`, and a queue written without the flag is byte-identical to before the field existed. A `proposed` feature is not frozen yet and a `done`/`dropped` one takes no work, so both are refused (`2`). Only that feature's own squad may claim the task - see [`feature`](cli-workflow.md#feature). |
| `--files` | Declare the files this task owns, comma-separated (`src/a.py,src/b.py` or a directory prefix `docs/Team/`). The lane packet prints them under **Files you own**, and `preflight` adds a `files` check that warns when the branch touches any other path. A warning, never a failure: a genuine cross-file fix declares the extra path with `task set --files` and names it in the self-check note. A task with no `--files` skips the check, so an undeclared task keeps its old check count. |

New tasks cannot start as `review` or `done`; the gates own those states.

#### `task list`

```text
teamwork task list [AGENT] [--all] [--status {todo,doing,selfcheck,review,blocked,done,dropped}]
```

List tasks, priority ordered.

#### `task next`

```text
teamwork task next AGENT [--peek] [--capacity N]
```

Atomically claim the highest-priority executable task of the role. `--peek` does
not claim it.

| Option | Meaning |
|---|---|
| `--peek` | Show what would be claimed, and claim nothing (the output lists every ready task as `ALSO READY`). |
| `--capacity N` | Claim up to `N` executable tasks at once, for a lane that works in parallel; one `task.claim` record is written per claimed task, so `trace` shows each claim. `0` or a negative value is treated as `1`, never as "take nothing". Default `1`. |

A lane that fills its capacity holds `LANE_WIP` (2) deliverables at once: one in
review plus the next in progress. `pulse` uses the same arithmetic to fill each
lane to its limit instead of handing work only to idle lanes; a Reviewer lane
takes one deliverable at a time.

A task that carries `--feature F-nnnn` belongs to one feature team: it is
executable by an instance iff the record's `owner` is that instance, or the
instance's `Agents/<Instance>/Team.md` names that owner, **and** the record is
`active`. An instance with no `under:` never executes a feature task, a leader
executes only its own, and a `ready` feature's tasks are queued and held. A task
with no `--feature` belongs to no team and stays executable by any instance of
its role. When everything ready is another team's, the command says so and exits
`3`:

```text
teamwork: Developer-2 (developer) has no executable task of its own team
  (2 ready in the queue, 2 held by another team)
  - T-0071 [P1] feature=F-0002 owner=TeamLeader-1
```

#### `task set`

```text
teamwork task set AGENT HANDLE [--claimed-by CLAIMED_BY]
    [--status {todo,doing,selfcheck,review,blocked,done,dropped}]
    [--priority {P0,P1,P2,P3}] [--deps DEPS] [--title TITLE] [--files PATHS]
    [--evidence EVIDENCE] [--authorize WHY [--by INSTANCE]] [--force REASON]
```

Update status, priority or dependencies. `--force` overrides evidence/self-check
/review gates, requires a reason, and is recorded and audited.

`--authorize WHY` is retired: a free flag is not an authorization, so this option
now exits non-zero. A **closed** lane - a diff a revert cannot undo (a migration or
schema path, a payment, a secret or auth path, a workflow that fires on merge, a
release exception, a deleted file) - is opened only by the CEO's ledger record,
written with `teamwork.py authorize <role> <T-id> --reason '<who said yes + evidence>'
--by <CEO instance>`.

`--files PATHS` declares or repairs the files the task owns (comma-separated);
`preflight` then warns when the branch touches any other path. It is the same
field `task add --files` writes, so a task that grows a second file mid-flight
declares it here instead of failing review on a surprise.

#### `authorize`

```text
teamwork authorize ROLE HANDLE --reason WHY [--by INSTANCE]
```

Record the CEO's authorization for a closed lane or a moved evaluator. The caller
is resolved from `TEAMWORK_AGENT` when it is set, else from `--by`, and any role
but `ceo` is refused. The command writes the task's `undo_authorized` and a
`task.authorize` ledger record; the ledger record is what `preflight` and a review
pass trust.

#### `task check`

```text
teamwork task check
```

Verify the whole task graph the queues describe: every dependency resolves to an
existing task, no task depends on itself, no dependency cycle exists (the path is
printed), no queue holds one open id twice, and every task has a priority. Exit
`2` lists every problem; `0` prints `0 problems in N role queue(s)`.

The same check runs on write: `task add` and `task set --deps` refuse with exit
`2` instead of writing a queue that cannot run, because `task next` would only
report the lane as idle.

#### `task reclaim`

```text
teamwork task reclaim AGENT HANDLE --as BY --reason REASON [--force REASON]
```

Take back a task whose owner went silent. It refuses while the owner still holds
a live slot (a working lane is not a silent one); `--force` with a reason takes
over a confirmed dead lane and is recorded.

#### `task rm`

```text
teamwork task rm AGENT HANDLE --by BY [--force REASON]
```

Remove a task (own role only).

#### `task archive`

```text
teamwork task archive AGENT
```

Fold that role's finished tasks out of the live queue and into its archive file,
so a long-lived role's `TaskQueue.md` stops growing and a `load` stays small. Only
`done` and `dropped` tasks move; an open task is never archived. Run it after a
merge, when the role's queue is longer than the work in front of it.

### `board`

```text
teamwork board
teamwork board --check [--json]
teamwork board --write [--json]
```

Cross-agent board with counts and each role's next task. `--check` compares the
two task tables of `docs/Team/Board.md` with the role queues and exits `1` naming
every stale row (`0` when equal); `--write` renders them from the queues and exits
`0`, naming every row it drops because no in-scope queue record carries it.
`--json` prints one object (`board`, `ok`/`written`, `tasks`, `queues`, and
`problems`/`dropped`) and is only valid with `--check` or `--write`. A board that
is missing its tables, or a queue set that cannot be read, is a setup error
(`2`), never a clean check.

The committed board is written by the **merging Reviewer**, not by the feature
branch: `pr merge` (and therefore a passing `review`) re-renders it from the
queues and commits it as a `chore(records)` change after the merge. A branch that
still carries its own render is not an error - `preflight` charges only drift the
branch itself caused - but the merge's re-render makes the carried copy irrelevant,
so no lane needs to hand-render before submitting. If that carried copy conflicts
with a base that moved, the rebase the probe prints should **drop** it (the merge
writes the file) instead of rendering it again. `board --write` is the repair
command for a board that is already on the base; a render that could not be
committed says so and names it.

### `parallel`

```text
teamwork parallel
```

Show free concurrency slots, ready work, and how many lanes to start.

### `pulse`

```text
teamwork pulse [--commit] [--interval INTERVAL] [--mode {off,observe,auto}]
               [--agent AGENT] [--spawn] [--no-scale]
```

CEO wake-up: print idle lanes, ready work and a dispatch plan. `--commit` applies
the assignments now. `--interval` stores the pulse interval in minutes. Exit code
`3` means nothing to dispatch. `--commit` also **sizes the roster to the work**: it
adds an instance for every `LANE_WIP` units of ready work and one Reviewer per
unclaimed deliverable, bounded by the per-role cap (4), the per-wake cap (6),
`LaneMax` and the free provider slots, then folds the seats it cannot feed. An
`observe`/`off` wake is a report: it claims nothing, adds nothing and retires
nothing. `--no-scale` dispatches to the current roster only.

### `swarm`

```text
teamwork swarm run [--lanes N] [--waves N] [--minutes MINUTES] [--lane-minutes MINUTES]
                   [--poll SECONDS] [--mode MODE] [--host HOST] [--by BY] [--dry-run]
                   [--no-scale]
```

The engine's own supervisor. It measures what is in hand - ready tasks and
unclaimed reviews, weighted 1 for prose, 2 for code, 3 for a
security/release/data unit and +1 for a bug - and starts `ceil(weight / 3)` lanes,
bounded by the free provider slots and `LaneMax` (default 8). Before the first
wave it sizes the **roster** to the same measurement (`instance add`, bounded by
the per-role and per-wake caps and the free slots; `--no-scale` skips it), so the
lane count is not capped by how many instances happened to be staffed. The number
is re-derived every wave, so the swarm scales up as the board grows and down (to
zero) as it drains, and each lane's budget follows its unit: 10 tool calls/10 min for
prose, 16/25 for code, 24/40 for a deep unit. It starts one detached process per
lane and returns; the next wake reconciles the finished lanes and computes the next
wave.

A claim with no live lane behind it (for example after `pulse --commit`) is
adopted for its instance; an assignment that leaves no self-check, PR or status
change gets a bounded retry (`LaneAttempts`, default 2), and past that the claim
stays on the board and the CEO decides. A deliverable in `review` becomes a
Reviewer lane. `--dry-run` prints the measured policy and the next wave and starts
nothing. `--lanes N` caps the policy, `--fixed --lanes N` turns it off. Dispatch
requires the `auto` accept mode (`PulseMode`), like `pulse --commit`.

```text
# Swarm (/project/.pi/Teamwork/Teams/Project)
# accept mode: auto (from default: no PulseMode in Settings.json) | attempts 2
# | swarm budget 60m | sizing: complexity
## complexity (score 6 -> moderate)
- ready: 3 task unit(s) (standard 3) from 1 queue(s)
- reviews: 0 unclaimed deliverable(s)
- assigned: 0 unit(s) claimed with no live lane
- queue: 3 open task(s), 0 open feature(s), 0 dependency edge(s)
- in flight: 0 lane(s), 2692 free provider slot(s)
- policy: up to 2 lane(s) this wave, bound by the complexity score (LaneMax 8);
  budget per unit: standard 16 call(s)/25m
```

```sh
teamwork swarm run --dry-run
teamwork swarm run --lanes 6 --minutes 90 --poll 5
```

### `lane`

```text
teamwork lane {start,list,status,logs,wait,stop,reap,preempt} ...
```

One lane is one child process with a packet in `Agents/<Instance>/Runs/<run>.md`,
a record in `Runtime/Lanes/<run>.json` and a log beside the packet. The record
survives the CLI call that started it.

#### `lane start`

```text
teamwork lane start --agent AGENT [--task TASK] [--review-owner ROLE] [--prompt TEXT]
                    [--prompt-file PATH] [--model MODEL] [--provider PROVIDER]
                    [--minutes MINUTES] [--tool-budget N] [--attempt N] [--attempts N]
                    [--resume] [--host HOST] [--print]
```

Start one lane. `--task` claims it (or `--review-owner` claims the review),
writes the packet and launches the host CLI; `--print` writes the packet and
prints the command without starting anything. `--resume` reuses the lane's host
session on a retry. The launcher is the detected host, `LaneHost`, or a
`TEAMWORK_LANE_CMD` template split without a shell.

#### `lane list`, `lane status`, `lane logs`

```text
teamwork lane list [--all] [--limit N] [--full]
teamwork lane status [HANDLE] [--live]
teamwork lane logs HANDLE [--lines N]
```

Inspect lanes: `list` shows live records by default, `status` reconciles each
record with its process, outcome file and budget before printing, and `logs` tails
a lane's output.

#### `lane wait`, `lane stop`, `lane reap`

```text
teamwork lane wait HANDLE... [--timeout SECONDS]
teamwork lane stop HANDLE [--reason REASON] [--by BY]
teamwork lane reap [--keep] [--by BY]
```

`wait` blocks until the named lanes end; `stop` signals a lane's process group,
records why and releases its provider lease; `reap` reconciles lanes that died
without writing an outcome, frees their slots and **recycles the seat of a
finished lane** under the roster's own fold policy: an instance whose lanes have all
ended, which holds no task, pen, slot or review claim, and whose role has no ready
work is retired (move-only to `Runtime/Retired/`, packet and log repointed so
`lane logs` still resolves). Two seats are never recycled by `reap`: **the CEO**
(the only voice to the user) and the **last instance of a gate role** (`ceo`,
`developer`, `tester`, `reviewer`), so a reap can free a surplus seat but cannot
strand the gate; `instance prune` is the command that drains the floor.
`--keep` reconciles the lanes but leaves the instances staffed.

#### `lane preempt`

```text
teamwork lane preempt HANDLE [--message M-0001] [--reason REASON] [--by BY]
```

Stop a lane because an urgent message displaced it: the lane is stopped, its task
is marked `paused` with the message id that displaced it, and a mailbox lane is
started for the recipient. `lane resume <T-id>` returns the task to `doing` once
the mailbox is empty. The supervisor runs this on its next wave for any instance
holding a pending `urgent` message, so an operator rarely needs it by hand.

### `slot`

```text
teamwork slot {acquire,release,list,renew,reap} ...
```

Reserve/release provider concurrency slots (respect the caps in
`Settings.json`).

#### `slot acquire`

```text
teamwork slot acquire --agent AGENT [--provider PROVIDER] [--task TASK] [--wait WAIT]
```

Take a slot; `--wait` seconds waits for a free one.

#### `slot release`

```text
teamwork slot release --agent AGENT [--provider PROVIDER] [--by BY] [--force REASON]
```

Give a slot back.

#### `slot list`

```text
teamwork slot list [--provider PROVIDER]
```

Show slots per provider.

#### `slot renew`

```text
teamwork slot renew --agent AGENT [--provider PROVIDER]
```

Extend the lease while still working.

#### `slot reap`

```text
teamwork slot reap [--provider PROVIDER]
```

Drop dead or stale slots.

## Coordination

Two records carry work that is not a task: a message to another agent, and an
item that needs a person.

### `message`

```text
teamwork message send --from SENDER --to TO --subject SUBJECT
    [--priority {urgent,high,normal,low}] [--body BODY] [--task TASK]
    [--reply-to M-ID] [--ttl-hours HOURS]
teamwork message inbox --for INSTANCE [--all] [--json]
teamwork message take M-ID --for INSTANCE --by BY
teamwork message done M-ID --for INSTANCE --by BY --result RESULT [--drop]
```

The mailbox is `Runtime/Mailbox/<Instance>/M-nnnn.json`, one file per message,
mutated under `Runtime/Locks/mailbox.lock`. It is not a second ledger: the ledger
records that a message was sent, taken and done; the mailbox holds the message.

| Verb | What it does |
|---|---|
| `send` | Queues a message for another instance. The subject is one line (120 chars), the body is capped at 4000. A recipient that is not in the roster is refused with exit `2` and the known names. |
| `inbox` | The pending messages in priority order, then oldest first. `--all` includes taken and done; `--json` prints one JSON object per message. |
| `take` | Claims a message for one lane, so a second lane of the same role cannot process it twice. Taking a message another lane holds is refused. |
| `done` | Closes it with the result (`--drop` records it as dropped instead). A message another lane took cannot be closed by you. |

Priority is the contract: `urgent` is the only one that preempts. The supervisor
stops the recipient's lane, marks its task `paused` with the message id, runs a
mailbox lane that drains the queue, and `lane resume` puts the paused task back.
`high`, `normal` and `low` never interrupt a step; they are read at the next step
(or in the lane packet, which opens with `## Messages for you`). Use a message for
a review finding the author must act on, a fact another role holds, an interface
change that invalidates a peer's work, or a hand-off - not to assign work (that is
`task add`) and not to report progress (that is the worklog).

### `claim`

```text
teamwork claim add --by BY (--path PATH | --task TASK | --area AREA) [--ttl MINUTES]
teamwork claim check VALUE
teamwork claim list [--json]
teamwork claim release C-ID
```

The claim register is the live, expiring record of who is touching what: a
second session that tries to claim the same value is refused before it writes,
not warned after. Claims live in `<bus_root>/claims/C-nnnn.json`, mutated under
`<bus_root>/.lock`, where `bus_root` is `$TEAMWORK_BUS` or
`<project>/.pi/Teamwork/Bus`.

| Verb | What it does |
|---|---|
| `add` | Takes a claim on a path, a task or an area. A live, unexpired claim on the same value is refused with exit `2`, naming the holder and the claim id. The same holder re-adding refreshes the TTL and keeps one record. |
| `check` | The live holder of a value, or `# VALUE is free` with exit `1`. |
| `list` | The live register only: an expired claim is not listed and does not refuse. |
| `release` | Drops one claim by id and frees its value; an unknown id is exit `2`. |

TTL defaults to 120 minutes and expiry is the garbage collection, so a dead
session never blocks a live one. A path is normalised against the project root,
so an absolute and a relative spelling of one file are the same claim.

### `attention`

```text
teamwork attention add --text TEXT --kind {authorization,decision,blocker,review} [--task TASK] --by BY
teamwork attention list
teamwork attention resolve M-ID --by BY --resolution RESOLUTION
```

An attention item is the one thing an agent may not decide alone: an
authorization, a decision that changes the goal, a blocker, or a review the CEO
must arbitrate. `add` records it (the intern protocol's "proactivity is a record"
path), `list` prints the open items oldest first, and `resolve` closes one with the
decision that settled it. The CEO reads this list; it is not a channel to the user.

## Reading a file

### `read`

```text
teamwork read PATH [--query TEXT]... [--budget BYTES]
               [--lines A-B] [--full] [--by BY] [--json]
```

The sparse read gate, adopted from [SparseRead](https://github.com/Liuzedooong/SparseReading)
(accessed 2026-11-13). It decides how much of one file enters context, and the
decision is visible:

| Mode | When | What you get |
|---|---|---|
| `native` | the file is under the 4 KiB gate, binary, or unsupported | the whole file, unchanged - the gate never makes a small read worse |
| `scout` | a large file and no `--query` | the first 40 lines, the line count and the `--query` that narrows it |
| `focus` | a large file with `--query` | only the matching line ranges, merged with 3 lines of context, each headed `start-end (N match(es))` and every line prefixed with its number |
| `verify` | `--lines A-B` | exactly those lines |
| `full` | `--full` | the native read, every line |

Every non-native pack ends with the bytes returned, the bytes saved and the
percentage of the file, and `--query` can be repeated (case-insensitive, any
match). `--budget` (default 4096) bounds the pack; a match left out is named in
the reason, and raising `--budget` (or `--full`) returns the rest. The command
appends a `read.sparse` ledger record with the mode, the returned and full bytes
and the saving, which `teamwork throughput` sums under `## sparse read`.

The gate exists because a whole `Archive.md` is ~0.63M tokens, `Decisions.md`
~0.1M and a large task queue ~0.18M: a lane that greps for an anchor and then
reads 30 lines is doing this by hand, and a lane that reads the file whole pays
for it. `--full` is always available, and `--json` returns the pack (mode,
snippets, bytes, saving) for a script.

## Live state

### `status`

```text
teamwork status [--json] [--agent INSTANCE]
```

Who is working, in full, and how many seats are idle, as one count. `--agent`
narrows the rows to one instance; an unknown name exits 2, a team with no
instance prints `- no instance` and exits 3, and the JSON feed exits 0 even when
empty.

The text form prints the aggregate header `# Status (B busy, I idle, A activated,
R retired)`, then `# Lanes (L live, E ended not shown)` with one line per **live**
lane only (an ended lane is history, not a row), then one line per **busy**
instance (task id, title, elapsed, progress percent), then one aggregate line:

```text
- idle: 12 seat(s) (activated 18, retired 4) - fold them: teamwork.py instance prune --keep-required
```

An idle seat is a seat to fold, not a row to read; `instance prune` retires it
(move-only to `Runtime/Retired/`). The CEO is the leader session, so a fresh pulse
heartbeat (`Runtime/Pulse.json`, written by every `pulse` wake) reads as
`dispatching` - the loop is its work - and it leaves the idle count while the
pulse is live. No line is wider than 110 columns.

`--json` emits schema 5:

```json
{
  "schema": 5,
  "generated": "2026-11-12T19:00:00",
  "count": 17,
  "counts": {"busy": 8, "idle": 9, "ready": 0, "review": 2, "lanes": 6,
             "activated": 21, "retired": 4, "lanes_live": 6, "lanes_ended": 419},
  "instances": [{"instance": "Developer-1", "role": "developer", "state": "busy",
                 "task": "T-0130", "title": "...", "elapsed_text": "12m",
                 "progress": "attempt 1/2, 60% of 25m", "progress_pct": 60,
                 "model": "deepseek-chat", "provider": "deepseek", "lane": "L-0383",
                 "lane_state": "running", "elapsed": 720,
                 "elapsed_seconds": 720, "budget_seconds": 1500,
                 "remaining_seconds": 780, "remaining_text": "13m",
                 "activity": "attempt 1/2, 60% of 25m", "stalled": false,
                 "last": "tests.run TS-0214 - 76 passed in 35s",
                 "last_at": "2026-11-12T18:59:41", "last_seconds": 19}],
  "lanes": [{"id": "L-0383", "instance": "Developer-1", "role": "developer",
             "task": "T-0130", "state": "running", "elapsed_text": "12m",
             "model": "deepseek-chat", "provider": "deepseek", "attempt": "1/2"}]
}
```

Schema 5 adds `elapsed_seconds`, `budget_seconds`, `remaining_seconds`,
`remaining_text`, `activity` and `stalled` to schema 4, all read by name from
the same rows; the text form above is unchanged. `last` is the newest ledger
event for that instance rendered as `action target - detail`, clipped to 200
characters; `last_at` is its timestamp and `last_seconds` its age. It is read
from a 64 KiB tail of `Ledger.jsonl`, so a
long history costs one seek per call; an instance with no event in that tail
carries `""` and `null` rather than a guess, and a busy instance with no event of
its own falls back to its role's newest event (an idle instance never does - the
line says what an active agent is doing).

`counts.lanes` always equals the length of the `lanes` array the same call
returns, so a header stays true under `--agent`; `counts.activated` is every
instance that ever ran a lane (or is staffed now), `counts.retired` the directories
under `Runtime/Retired/`, and `counts.lanes_live`/`lanes_ended` count every lane
record, not just the six rows returned. Lanes are live first, then the
most recent by `created` (id ascending as the tiebreak), bounded to 6; a review
lane carries `task: ""`; the order is stable across two calls with no state
change. `model` and `provider` resolve once per call from
`Settings.json` -> `Models.agents[<Instance>]`, else `Models.roles[<role>]`, else
`""` for both - an unset model is never guessed.

### `ui`

```text
teamwork ui [install|status] [--host NAME] [--dest PATH] [--dry-run]
```

Two surfaces are supported, one per host, each with its own install target: the
host whose package declares `pi.extensions` installs and renders the
`extensions/tw-status.ts` widget (setWidget/setStatus) above the editor plus a
footer status line, and the TUI host installs the `plugins/tw-status` plugin, which
claims `home.footer.status` and renders a compact status/footer line - both poll
`status --json`. There is no right-sidebar panel and no widget on any other host.
A host loads adapters from its own
directories, never from a skills directory, so shipping the file draws nothing:
`install` copies the renderer into the detected host's target and registers it
once, and `status` is the read-only report the operator reads on every host.

On the host whose package declares `pi.extensions` the target is
`<agent>/extensions/` with an entry appended to `<agent>/settings.json`; `--host`
selects the target agent directory and `--dest` overrides the skills directory. On
the TUI host the target is that host's plugin directory (auto-discovered from its
config directory); `--host` is ignored, `--dest` overrides the plugin directory,
and `install` prints a config hint only when discovery needs help - add
`"file://<config>/plugins/tw-status"` to the `plugins` array in the host's main
config file (or `cli.json` for TUI-only plugins) - but never edits either file. The
exact plugin directory and config filenames are in `references/Adapters.md`.

`status` exits `1` when the host would draw nothing (`lane display missing`,
`not registered`), which is what makes the check scriptable; `install` exits `0`
once the copy and registration are in place and is refused on unsupported hosts.
`--dry-run` prints what it would write and writes nothing. The default action is
the report. `TEAMWORK_AGENT_HOST` pins host detection when the markers are
ambiguous.

npm stays the install/update path: an npm install or update writes the skill
files but does not register the lane display; run `teamwork ui install` once on
the detected host and use `teamwork ui status` to check, which reports without
writing and exits `1` when the host would draw nothing. A host whose package
declares `pi.extensions` needs no extra step; `ui status` stays read-only on every
host.

## Memory

### `load`

```text
teamwork load AGENT [--limit LIMIT]
```

Print the ROLE's short-term memory (startup context), then its open lessons
(first 10) and the top 10 active project knowledge records, with the counts of
fixed lessons and superseded knowledge. The ranking and caps are the memory
model's; the full lifecycle is in `references/State.md`.

A name this team cannot resolve - no registered instance, and no role directory
for a canonical role - is refused with exit `1` and creates nothing, and the
refusal lists the roles the team does know (`Roles/<Name>/` on its own is not
proof: an old `remember` bug could create one for any spelling).

### `remember`

```text
teamwork remember AGENT TEXT [--by BY] [--src SRC] [--rev REV]
    [--layer {short,long}] [--key KEY] [--importance IMPORTANCE]
    [--tags TAGS] [--pin]
```

Add or update an entry in the ROLE's shared memory. It takes the role's memory
pen for the duration of the write (and the consolidation that follows it), so a
peer's concurrent write waits its turn instead of interleaving; `--by` should name
the instance, because that is who the implicit lease names. A name the team
cannot resolve is refused with exit `1` before any directory is created, so a
typo never becomes a role.

### `global`

```text
teamwork global TEXT [--by BY] [--src SRC] [--rev REV]
    [--key KEY] [--importance IMPORTANCE] [--tags TAGS] [--pin]
```

Add or update an entry in global shared memory (CEO-owned).

`--by` names who recorded the entry, `--src` what it comes from (a task, a
document, a run) and `--rev` the revision it was verified at. The audit gate
reports a memory entry without a `by` as a blocker, so a global entry is
recorded with its provenance the same way a role entry is.

A merge never overwrites provenance that is already there. The three fields
describe one recording act and travel together: an entry recorded without an
author is completed by a later writer, an entry that already has an author
keeps it, and a later writer who is not the author can neither take over the
entry nor graft their own `src` and `rev` onto it.

### `recall`

```text
teamwork recall [QUERY] [--agent AGENT] [--all] [--global]
    [--layer {both,short,long}]
```

Search memory.

### `touch`

```text
teamwork touch AGENT HANDLE [--layer {short,long}] [--by INSTANCE]
```

Mark an entry as used; `HANDLE` is an `M-0003` id, a key, or a substring.

### `forget`

```text
teamwork forget AGENT HANDLE [--layer {short,long}] [--by INSTANCE]
```

Delete an entry.

### `consolidate`

```text
teamwork consolidate [--agent AGENT] [--all] [--dry-run] [--by INSTANCE]
```

Promote stale short-term entries and evict long-term overflow. It needs the role's
memory pen like any other write; `load` runs it opportunistically and skips it
silently while a peer holds the pen.

### `stats`

```text
teamwork stats [--agent AGENT] [--all]
```

Show memory sizes and cap violations.

### `metrics`

```text
teamwork metrics [--format prometheus|otel|otlp] [--export --endpoint URL]
```

Export live team metrics (open tasks, review queue depth, reviewer lanes, ledger records) in Prometheus text or OpenTelemetry JSON format. `--export` renders the OpenTelemetry document and POSTs it to `--endpoint` over OTLP/HTTP; it prints `ok`, `status` and `reason` and exits `2` when the collector rejects the document. Without `--export`, stdout is unchanged from earlier releases.

### `policy`

```text
teamwork policy [--org PATH] [--repo PATH] [--check-path PATH ...] [--tokens N] [--usd AMOUNT] [--json]
```

Load org-baseline and repo-override `policy.toml` rules, classify changed paths into `fast`/`standard`/`deep` profiles, flag protected paths, and evaluate FinOps token/USD budgets (exits `2` on hard-stop, negative/non-finite inputs, or protected-path violations).

### `health`

```text
teamwork health [--json] [--db PATH] [--org PATH] [--repo-policy PATH] [--skip-git-check]
```

Run enterprise health and readiness checks across git cleanliness, Policy-as-Code validity, SQLite-WAL storage, and Ledger JSONL integrity (exits `2` on `fail`).

### `doctor`

```text
teamwork doctor [--db PATH] [--json]
```

Run one-shot operability diagnostics: health, configuration validity, ledger
chain integrity and the presence of the capability secret. Text output prints
sorted `key=value` lines (`capability_secret`, `config`, `health`, `ledger`);
`--json` emits the same four keys as one JSON object. Secret values are never
printed: the capability secret reads `<set>` when present and `<missing>` when
absent. Pass `--db PATH` to include a SQLite store check. Set
`TEAMWORK_SKIP_GIT_CHECK=1` to omit the git repository and cleanliness check.
Exit `2` when health is degraded or failed, configuration is invalid, the
ledger check fails or the capability secret is missing; otherwise `0`.

### `federate`

```text
teamwork federate --manifest PATH [--json]
```

Load a multi-repo TOML federation manifest, detect dependency cycles fail-closed (exits `2`), and print ready cross-repo tasks plus parallel topological waves.

## Enterprise operations

These commands add the HTTP control plane, SQLite maintenance, SARIF import,
configuration display, SLO evaluation and capability tokens. They share the
global `--project`/`--team` options; on grouped commands those options go before
the verb. Every command below exits `2` on failure and never prints a signing
key, token or password value.

### `serve`

```text
teamwork serve --host 127.0.0.1 --port 8765 --signing-key-env TEAMWORK_WEBHOOK_KEY [--db PATH]
```

Read the named environment variable as the webhook HMAC signing key; a missing
or empty value is one error and exit `2`. Start the foreground HTTP control
plane on the requested host and port and print the listening URL. `/healthz` is
a process liveness probe, `/readyz` is dependency-aware, `/metrics` exposes the
live Prometheus document and `/webhook` requires a valid `X-Teamwork-Signature`.
Ctrl-C closes the server and exits `0`.

### `db`

```text
teamwork db [--path PATH] [--json] { backup --dest PATH | restore --src PATH [--force] | verify | migrate }
teamwork db { backup | restore | verify | migrate } --path PATH [--json] ...
```

Operate on one SQLite database. `--path` and `--json` are accepted either
before or after the `db` subcommand verb. Each verb prints sorted `key=value`
lines (or JSON with `--json`) and exits `2` when `ok=false`.

### `db backup`

```text
teamwork db backup --path PATH --dest PATH
teamwork db --path PATH backup --dest PATH
```

Checkpoint the WAL and copy the live database to `--dest`; prints `ok`, `bytes`
and `checkpoint`.

### `db restore`

```text
teamwork db restore --path PATH --src PATH [--force]
teamwork db --path PATH restore --src PATH [--force]
```

Replace `--path` from `--src` through a verified temporary image; an existing
destination is refused unless `--force` is given. Prints `ok`, `rows` and
`reason`.

### `db verify`

```text
teamwork db verify --path PATH
teamwork db --path PATH verify
```

Report `integrity`, `schema_version` and `journal_mode` without mutating the
database.

### `db migrate`

```text
teamwork db migrate --path PATH
teamwork db --path PATH migrate
```

Apply the store migrations and print `from` and `to` schema versions.

### `sarif import`

```text
teamwork sarif import --file PATH [--json]
```

Parse a SARIF 2.1.0 document, normalise every finding level to the repository
severity set and route findings by `config.SCAN_ROUTE`. The table groups
findings by owner; `--json` emits `total` and `routed` as JSON. An unreadable
file is one error and exit `2`.

### `config show`

```text
teamwork config show [--effective] [--json]
```

Print `TEAMWORK_*` environment values, repo configuration and resolved policy
values. Any variable whose name contains `KEY`, `TOKEN`, `SECRET` or `PASSWORD`
is printed as `<set>` (or `<empty>` when blank) and never in clear text.
`--effective` adds the resolved integer settings, which are validated through
the config module; a malformed integer exits `2`.

### `config check`

```text
teamwork config check [--json]
```

Report unknown or renamed `TEAMWORK_*` configuration keys and the resolved
integer, float and enum settings. Text output prints `status`, `unknown`,
`renamed` and `invalid`, then each `env.KEY` and `effective.KEY` value; `--json`
emits those fields as one JSON object. A key whose name contains `KEY`, `TOKEN`,
`SECRET` or `PASSWORD` is printed as `<set>` (or `<empty>` when blank), and the
legacy `TEAMWORK_CAPABILITY_KEY` is reported as renamed to
`TEAMWORK_CAPABILITY_SECRET`. Exit `2` when a setting is malformed, otherwise
`0`.

### `slo evaluate`

```text
teamwork slo evaluate [--json]
```

Count open tasks from the live team records and evaluate them with the default
SLO thresholds. `--json` emits `open_tasks` and `violations`. A high-severity
violation exits `2`.

### `capability issue`

```text
teamwork capability issue --secret-env NAME --subject S --scope S ... [--json]
```

Read the HMAC secret from `--secret-env`, issue a scoped token for `--subject`
with one or more `--scope` values and print `subject`, `scopes` and `token` (or
JSON with `--json`). The secret itself is never printed; a missing secret exits
`2`.

### `capability verify`

```text
teamwork capability verify (--token T | --token-env NAME) [--secret-env NAME] --scope S [--json]
```

Verify a token supplied via `--token` or `--token-env` (pass exactly one)
against `--scope` using the secret in `--secret-env` (default
`TEAMWORK_CAPABILITY_SECRET`). Print `ok`, `subject`, `scopes` and `reason` (or
JSON with `--json`); a missing secret or a failed verdict exits `2`.


## MCP server and local daemon

These two commands expose the read-only MCP stdio server and the explicit local
daemon lifecycle. The global `--project`/`--team` options go before or after the
group verb. Every verb below exits `2` on failure and never prints a secret.

### `mcp serve`

```text
teamwork [--project PATH] [--team NAME] mcp serve
```

Read JSON-RPC 2.0 requests from stdin using either `Content-Length` framing or
newline-delimited JSON (NDJSON). Write one JSON response per request to stdout,
and process JSON-RPC notifications (messages without an `id`, such as
`notifications/initialized`) without emitting an error reply. The four
read-only tools are `team_board`, `task_list`, `criteria_list` and
`health_check`; `initialize`, `ping` and `tools/list` are also answered. An
unknown method returns error `-32601` and bad parameters return `-32602`. EOF
ends the stream with exit `0`; a stream failure prints one line on stderr and
exits `2`. The server opens no socket and writes no file.

```text
$ printf '{"jsonrpc":"2.0","id":1,"method":"ping"}\n' | teamwork mcp serve
{"id": 1, "jsonrpc": "2.0", "result": {}}
```

### `daemon start`

```text
teamwork [--project PATH] [--team NAME] daemon start [--foreground] [--host HOST] [--port PORT] [--signing-key-env ENV] [--db PATH] [--json]
```

Start the local control-plane daemon. `--foreground` keeps it in this process;
`--host` defaults to `127.0.0.1` and `--port` defaults to `0` (an OS-assigned
port; validated in `0..65535`). `--signing-key-env` names the webhook signing
key environment variable (default `TEAMWORK_WEBHOOK_KEY`), and `--db` sets an
optional `SQLiteStore` path. A live pid file refuses a second start. Prints
sorted `key=value` lines (or JSON with `--json`: `ok`, `pid`, and `host`/`port`
on success, or `ok=false`, `pid` and `reason` on refusal) and exits `2` when
`ok=false`.

### `daemon stop`

```text
teamwork [--project PATH] [--team NAME] daemon stop [--json]
```

Stop the running daemon by pid: `SIGTERM`, a bounded wait, then `SIGKILL` if it
is still alive. Prints sorted `key=value` lines (or JSON with `--json`: `ok`,
`pid`, `reason`) and exits `2` when `ok=false`. A pid file with no live process
is a clean stop.

### `daemon status`

```text
teamwork [--project PATH] [--team NAME] daemon status [--json]
```

Report `running=true|false` and `pid` as sorted `key=value` lines (or JSON with
`--json`); a stopped daemon is a normal result and always exits `0`.
`Runtime/daemon.pid` holds only the pid, while `Runtime/daemon.json` (`0600`)
holds `pid`, `host`, `port` and `token`.

```text
$ teamwork --project . daemon status
pid=None
running=false
```


## Deploy without a container runtime or to Kubernetes

`teamwork deploy` generates native host service definitions or production
Kubernetes/Helm manifests. It writes files only and never installs a third-party
tool, starts a service or contacts a network. All `deploy` verbs accept `--json`
(JSON output is always emitted).

| Leaf | What it does |
|---|---|
| `teamwork deploy plan` | Print the generated native service plan as JSON; writes nothing. |
| `teamwork deploy apply` | Write a 0600 signing key, an env file and the native service definition. |
| `teamwork deploy status` | Report which generated native files exist. |
| `teamwork deploy k8s` | Generate hardened Kubernetes Deployment (`DEFAULT_K8S_REPLICAS = 1`, `Recreate`), Service, PDB, and `NetworkPolicy` manifests (`--name`, `--storage-size`, `--replicas`, `--namespace`, `--image`, `--ingress-host`, `--port`, `--json`). |
| `teamwork deploy helm` | Generate a Helm chart (`Chart.yaml`, `values.yaml`, `templates/secret.yaml`, and templates) for the control plane (same container flags as `k8s`). |
| `teamwork deploy harness` | Plan, sync, or verify the skill bundle, companion skills, and optional instruction bridge files for target or detected agent harnesses (`--target`, `--scope`, `--dest`, `--home`, `--bridge-rules`, `--apply`, `--check`, `--json`). |

The native target is a systemd user unit on Linux, a launchd `LaunchAgents` plist on
macOS and a scheduled-task installer script on Windows. Use
`--deploy-system <Linux|Darwin|Windows>` to generate another host's files from
one machine, `--home PATH` to redirect the user root, and `--port` to change the
bind port. Apply the generated `apply_hint` yourself when you are ready; the
command never does it for you. For Kubernetes, Helm, Postgres/Redis HA backends,
and Ingress TLS, see [Kubernetes deployment](kubernetes.md); the container Compose
path stays documented in [Installation](install.md) and
[Container deployment](container.md).

## Sandboxed execution

```console
$ teamwork sandbox probe [--backend auto|podman|docker|bwrap|apple-container] [--json]
$ teamwork sandbox run [--backend NAME] [--worktree PATH] [--state PATH] [--image IMAGE] \
    [--network none|bridge] [--memory 2g] [--cpus 2] [--pids 512] [--allow-env NAME] \
    [--dry-run] -- CMD...
$ teamwork sandbox bootstrap [--backend NAME] [--offline PATH] [--vm-image PATH] [--dry-run | --yes] [--json]
$ teamwork sandbox auth [--image IMAGE] [--build] [--dry-run]
$ teamwork sandbox status --lane <run-id> [--json]
$ teamwork sandbox stop --lane <run-id> [--json]
$ teamwork sandbox exec --lane <run-id> [--env NAME=VALUE ...] [--timeout SECONDS] [--json] -- <command>
```

`status` reads the lane record and reports its per-lane session; a lane started
in `local` or `readonly` mode has none and is an error. `stop` removes the
container by its deterministic name and is idempotent: a second call reports
`absent` and still exits `0`.

`exec` runs one tool command inside the lane session; the argv after `--` is
passed verbatim, the working directory is `/workspace`, and the agent host stays
outside. `--env NAME=VALUE` is repeatable and literal: names must pass the exec
allowlist (fixed `EXEC_ENV_ALLOWLIST` plus `SandboxExecEnvAllowlist` /
`TEAMWORK_SANDBOX_EXEC_ENV_ALLOWLIST`), denied or unknown names fail before any
runtime call, and values are never host-expanded. `--timeout` is `1..3600`
seconds, default `900`. The host holds
`Runtime/Lanes/<lane>/.exec.lock` for the whole call (`fcntl.flock` on POSIX,
`msvcrt.locking` on Windows); a second exec waits 5 s then exits `2`. At
`ab1b6bbb` the Windows arm was missing and `exec` failed with
`ModuleNotFoundError: No module named 'fcntl'`; `d86cc52f` adds it.

A timeout kills the host client and then stops the container unconditionally. A
proven stop prints `"timed_out": true`, `"exit_code": -1`,
`"cleanup": "container-stopped"` and exits `124`; a stop error or a still-running
container prints the error object and exits `2`, never a success envelope. The
JSON form has exactly `ok`, `lane`, `exit_code`, `timed_out`, `stdout`,
`stderr`, `duration_ms` and `cleanup`; `ok` is true only for exit `0` with
`timed_out` false. A normal command exits `0` when `ok`, otherwise its own exit
code. See [sandboxed execution](sandbox.md) §3.1 and §4.1 for the full contract.

```console
$ teamwork sandbox status --lane L-0171
L-0171 podman teamwork-teamwork-l-0171 running
$ teamwork sandbox status --lane L-0171 --json
{"ok": true, "lane": "L-0171", "backend": "podman", "container": "teamwork-teamwork-l-0171", "state": "running", "exit_code": null, "state_dir": "/opt/teamwork/Runtime/Lanes/L-0171/state"}
$ teamwork sandbox stop --lane L-0171
L-0171 teamwork-teamwork-l-0171 removed
$ teamwork sandbox stop --lane L-0171 --json
{"ok": true, "lane": "L-0171", "container": "teamwork-teamwork-l-0171", "stopped": true}
```

`status --json` has exactly `ok`, `lane`, `backend`, `container`, `state`,
`exit_code` and `state_dir`; `state` is `created`, `running`, `exited` or
`absent`, and `exit_code` is an integer or `null`. `stop --json` has exactly
`ok`, `lane`, `container` and `stopped`; `stopped` is `true` when a container was
removed and `false` when it was already absent. The text forms print one line and
no other stdout.

An unknown lane, a lane with no `sandbox_backend`, and a teardown failure exit
`2` with one error object and no traceback. With `--json` that object is the only
stdout; without it stdout is empty and the message goes to stderr:

```console
$ teamwork sandbox stop --lane L-9999 --json
{"ok": false, "lane": "L-9999", "error": "unknown lane L-9999"}
$ teamwork sandbox status --lane L-0171
lane has no sandbox session
```

`probe` reports the selected backend, every alternative and its readiness (a
stopped Docker daemon or Podman machine is unavailable, not silently skipped). The
one-shot preference is Podman, then bubblewrap (Linux) and Docker on Linux; Apple
`container`, Podman and Docker on macOS, where Apple `container` is listed only on
macOS 26 Apple silicon; Podman and Docker on Windows, which has no bubblewrap or
Apple `container` candidate. A requested backend that is unavailable is an error,
never a silent local fallback. The Phase 2/3 lane session is narrower: Podman
first, Docker second, on all three hosts, and no other backend.

`run` mounts only the task worktree at `/workspace` and a lane state directory at
`/state`; it never mounts the project root, `.pi`, `HOME`, SSH or the container
socket. The container plan is read-only-root, cap-drop-all, no-new-privileges,
with CPU, memory and PID limits and `--network=none` by default. `--dry-run`
prints the exact argv and starts nothing.

`auth` prepares the `agent-container` plane: with `--build` it builds
`Dockerfile.agent`, then runs the image's provider login once in a container and
writes the credential to `Runtime/AgentAuth` (never the repository or image).
`--dry-run` prints the exact docker command. The image is
`teamwork-agent:local`; `--image` overrides it. See
[sandboxed execution](sandbox.md) 6.2 for the mounts and the one-time login.

With `SandboxMode=container`, lane start creates one session after the task
worktree exists and writes `sandbox_backend`, `sandbox_container` and
`sandbox_state` to the lane record. The lane packet then points every repository
command at `teamwork sandbox exec --lane <run-id> -- <command>`; a `local` or
`readonly` packet is unchanged. A create failure stops any partial container
and fails the lane closed: no host wrapper starts and no command runs locally.
Teardown runs on stop, normal finish, reap and supervisor timeout. With
`SandboxMode=agent-container`, the wrapper, agent CLI and model client start in
the lane container itself; the project is mounted at `/project`, the packet is
rewritten to container paths, and the host keeps only the supervisor. See
[sandboxed execution](sandbox.md) for the lifecycle, mount contract, hardening
flags, exec environment and bootstrap.

Containers share the host kernel and are not a hard boundary for actively
hostile code; use a microVM (Kata, gVisor, Firecracker) on Linux for that tier.
The migration plan is in the [agent isolation report](https://github.com/Nidvue/Teamwork/blob/main/docs/Team/reports/agent-isolation-2026-12-04.md) (accessed 2026-12-04).

## The rest of the reference

- [CLI reference (this page)](cli.md) - every command, grouped by job.
- [CLI: records and knowledge](cli-records.md) - learning, context, criteria and tests.
- [CLI: review and governance](cli-review.md) - review, archive, decisions, disputes, red lines, skills.
- [CLI: feature teams and git workflow](cli-workflow.md) - features, branches, PRs, commits, hooks.
- [CLI: audit and control](cli-audit.md) - ledger, trace, coordination, loop, model, scripts.
