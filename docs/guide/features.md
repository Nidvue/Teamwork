# Features - Nidvue Teamwork

Owner: Technical Writer.

Related: [Home](../index.md) · [Usage patterns](usage.md) · [Operations](operations.md) · [Alternatives](alternatives.md) · [Roadmap](roadmap.md) · [CLI reference](cli.md)

The full feature set behind the five-line pitch on the home page. Each row names
what the team actually does, not what it aspires to: if a claim here is not
exercised by a command or a gate, it does not belong on this page.

## 1. Why Teamwork

Three structural claims a competing orchestrator cannot copy cheaply. They are
the reason the protocol looks the way it does, and each one is measurable.

| # | Differentiator | What it means in practice |
|---|---|---|
| 1 | **Evidence or `UNVERIFIED`** | A task cannot reach `done` without a recorded `command @revision -> result`. Evidence is a packet - baseline, action, result, hashed artifact, replay - and a bug fix must prove the failure before the fix. `teamwork loop` refuses `STOP` while any criterion or required test layer is unverified. |
| 2 | **Role-shared memory** | Memory and the priority queue belong to the **role**, not the instance (`Roles/Developer/` is shared by `Developer-1..N`). Any role can run several instances, and **one instance at a time revises that role's memory** (`memory claim` / `memory release`), so peers never interleave edits; a lease that runs long is **contested by a peer and ruled by the CTO** (more time, or the lock removed). Agents reuse verified facts instead of re-asking, and the CEO pulse feeds every idle lane. |
| 3 | **Hash-chained audit trail** | Every mutation is appended to `Ledger.jsonl` with `by` / `src` / `rev` provenance. `ledger verify` detects tampering, `trace T-0007` follows a claim end to end, and `ledger export` writes a manifest anyone can check without trusting the team. |

## 2. Features

| Feature | What you get |
|---|---|
| Autonomous org | 16 role charters - the 15-role org (CEO, CTO, COO, CFO, Architect, Product Manager, Project Manager, Designer, Developer, Tester, Release Engineer, Technical Writer, Data Engineer, Reviewer, Security Auditor) plus a Team Leader per feature. The hierarchy is visible, not just enforced: `teamwork map` prints CEO -> CTO -> each leader with its `F-nnnn` and the squad under it, the unattached squad as the CTO's pool, and the independent lanes on their own line; `teamwork instance list` prints every instance's manager. A squad member escalates to its leader, the leader to the CTO. |
| Two-stage quality gate | The author self-checks with a real test, then a **different** role verifies the artifact against the requirement - what no independent lane verified at that revision - and cites the recorded results it does not repeat. Only the Reviewer may merge. |
| Review throughput | Risk-tiered review packets (`fast`/`standard`/`deep`) that list the records you may cite, `--credit` so a review does not re-run a gate another role already ran at the same revision, a delta re-review after a fail, a profile-aware claim lease (20/40/80 min, capped), `review --next` to claim and packet in one step, priority/age queue ordering, and capacity guidance so the Reviewer queue is not the bottleneck. |
| Built-in memory | Three layers in one store: short-term memory captured from each lane's exit line (`key` = `lane:<T-id>`, the branch head at exit), long-term memory a stale entry is promoted into, and an archive behind it. Memory belongs to the **role**, so `Developer-1..N` read the same file; one instance holds the pen (`memory claim`) while a peer that waits too long contests it and the CTO rules. `memory verify` re-checks every cited revision and path, `memory dream` proposes promotions, `memory pack` assembles a task-scoped pack under a byte budget, and `recall` searches what `load` never prints. |
| Live agent state | `teamwork status` prints the busy instances in full and one aggregate line for the idle seats (`idle: 12 (activated 18, retired 4)`), plus live lanes only; `status --json` is a stable feed (schema 5) carrying `instances`, `lanes`, `counts` (including `activated`, `retired`, `lanes_live`, `lanes_ended`) and each row's model and provider. The display is optional, imports only host peers and adds no dependency. Two surfaces are supported: the host whose package declares `pi.extensions` renders the feed as a bounded widget (12 lines, 100 columns, one collapsed idle line, 2 s refresh) via `extensions/tw-status.ts` (setWidget/setStatus); the TUI host renders a compact status/footer line via the `plugins/tw-status` plugin claiming `home.footer.status` and polling `status --json`. There is no right-sidebar panel and no widget on any other host, and `ui status` stays a read-only diagnostic everywhere. `--agent NAME` narrows the panel to one instance. |
| Agent-to-agent mailbox | A message is a record with a priority (`urgent` > `high` > `normal` > `low`), a subject, an optional body and the task it concerns, stored under `Runtime/Mailbox/<Instance>/`. Every lane packet opens with `## Messages for you` in priority order, so the recipient sees its mail without polling; `message take` makes exactly one lane process a message and `message done` closes it with the result. An `urgent` message is the one preemption: the supervisor stops the recipient's lane, marks its task `paused` with the message id, runs the mailbox lane and resumes the task afterwards. |
| Token economy | `teamwork read <path> --query` is the sparse read gate: under 4 KiB the whole file, above it only the matching line ranges with `path:line` provenance inside a byte budget, with `--lines`/`--full` fallbacks; every read records its saving and `throughput` sums it. `harness budget` measures the startup read against the `AlwaysOnBudgetKb` cap (106496 B) per instance and fails the audit when a row is over; `--recallable` reports what long-term memory and fixed lessons cost even though `load` never prints them. Three mechanisms keep the number down: the memory index (a capped block instead of every entry), the `ctx://` tree with L0/L1/L2 levels, and read-by-id commands (`archive --task`, `decision list`, `trace`, `context find`) that answer a question without loading a whole record file. `throughput` reports the surface bytes with the latency and rework numbers. |
| Live lane display | `swarm run` starts every lane as a detached process; the host whose package declares `pi.extensions` draws the wave with the `extensions/tw-status.ts` widget (setWidget/setStatus) and the TUI host draws it with the `plugins/tw-status` plugin claiming `home.footer.status`, both polling `status --json`. A skills directory is never read as an extension or plugin directory, so `init` registers the display on the two supported hosts by default (`TEAMWORK_AGENT_HOST` pins detection), `teamwork ui install|status` does it on demand or reports it, and `ui status` exits non-zero when the host would draw nothing (`init --no-ui` and `TEAMWORK_UI=off` opt out). There is no right-sidebar panel and no widget on any other host; `ui status` stays a read-only diagnostic on every host. npm remains the install/update path: it writes the skill files, and a host whose package declares `pi.extensions` needs no extra registration. |
| Parallel lanes | Freeze interfaces first, then developer, tester and designer lanes run concurrently against one frozen contract, and the dispatch is **asynchronous**: a wake starts the next wave and returns, every lane is a detached process, and the next wake reconciles and refills (`--wait` is the batch mode). The roster follows the work: `pulse --commit` adds an instance for every `LANE_WIP` units of ready work and one Reviewer per unclaimed deliverable (bounded by the per-role cap, `LaneMax` and the free slots), so no single lane and no single Reviewer becomes the bottleneck; `--no-scale` opts out and idle seats are folded back. |
| Own lane runtime | `teamwork swarm run` computes every wave from the board (ready tasks, unclaimed reviews, free provider slots, unfinished assignments), **sizes the wave from the measured weight of the work** (1 prose, 2 code, 3 deep, +1 bug -> `ceil(weight / 3)` lanes, re-measured every wave, bounded by `LaneMax`), starts one detached agent process per lane with a packet and a per-profile hard budget, and reconciles each lane from `Runtime/Lanes/<run>.json` plus its outcome file. A claim with no live lane is adopted, an assignment that leaves no self-check, PR or status change is retried within `LaneAttempts`, and `pulse --commit` runs the whole thing on every wake by default, with `--no-spawn` as the report-only opt-out. `lane start|status|logs|wait|stop|reap` is the inspection surface; a host CLI is the only thing the engine needs from a host. |
| Sandboxed execution | `agent-container` runs one container per lane (Docker or Podman) with the task worktree and lane state mounted and nothing else; `bwrap` is the Linux jail; `local` is an explicit no-isolation mode. The mode is fail-closed: with no ready backend, lane start fails and `local` is never substituted, and `sandbox probe` reports every backend with its reason. On Windows the container backend needs Docker Desktop's Linux engine. |
| Measured prose | Every document passes `make prose` (`scripts/check_prose.py`): high-precision AI-tell families fail an added line, and `--before/--after` refuses a rewrite that drops a number, identifier, URL or quote. The written standard in `AGENTS.md` covers rhythm, transitions, conclusion colons and information conservation; measured non-tells are documented as refusals, not rules. |
| Layered tests | Each role designs, builds and runs its own test layer (`unit`, `integration`, `acceptance`, `ui`, `security`, ...); `tests plan` shows coverage and gaps. |
| Designed images | The Designer owns every visual asset, raster **and** vector, and decides what the deliverable needs: vector first (SVG, diagram-as-code), and for a raster `imaging probe` picks the best available text-to-image model (cloud first, else local, else SVG), then plan -> 4+ candidates -> visual review -> improve until it passes -> integrate, with privacy and licence rules. |
| Stop condition as a record | Acceptance criteria are machine records, not checkboxes. The loop stops only when they are all verified. |
| Role-shared state | One memory and one priority queue per role, shared by any number of its instances, with one revising instance at a time (`memory claim`); a private, disposable workspace per instance. An idle instance is folded rather than left holding a seat: `pulse --commit` retires the surplus on every wake, `instance prune` drains every idle seat (move-only to `Runtime/Retired/`, role memory kept), and `instance add` restaffs on demand. |
| Learning loop | Every role keeps its own `Lessons.md` for mistakes it will not repeat, and the team keeps one `Knowledge.md`; a repeated failure can become a `tw-` mistake skill, and `load` surfaces open lessons and the top-ranked project knowledge. |
| File ownership | A task declares the files it owns with `task add --files 'src/a.py,docs/Team/'`; the lane packet prints them under **Files you own**, and `preflight` adds a `files` check that warns when the branch touches any other path - a warning, never a failure, so a cross-file fix declares the extra path and names it in the self-check note. An undeclared task skips the check. |
| Concurrency control | Provider slot leases respect per-provider caps, so N agents never overload a model endpoint. |
| Disputes and tribunal | A challenged design goes through evidence rounds; a 3-round deadlock is ruled on by the CEO + CTO + CFO and recorded. |
| Portable, dependency-free | CPython 3.11-3.13 on Linux, macOS and Windows. **Zero third-party runtime dependencies.** |
| Enforced standards | One canonical toolchain per language, run by the team: `ruff format`, `ruff check`, and `mypy src/teamwork` all gate CI as blocking checks; the full per-language table is in `references/Engineering.md`. |
| Automatic model routing (off by default) | `teamwork model auto` detects the running agent host where the environment identifies it and plans the strongest available model for the decision lanes and the economy model for the mechanical lanes. The model the user configured is the default; nothing switches until the user's explicit demand (`model auto --apply --allow-switch --reason '<who asked>'`). Every lane's model is configurable independently (`model set <agent>`). |
| Clean, modular history | Work commits are rebased and squashed before review, each task then lands as one commit merged locally by the Reviewer (a merge commit on `main`, source branch deleted), and the naming policy (PascalCase directories, ecosystem-correct files) is written down rather than argued about. |
| Skill first, engine optional | The product is a skill: `SKILL.md`, role charters, references, templates and the stdlib-only engine in one directory. Any agent host that loads skills or reads `AGENTS.md` runs the same protocol (optional adapter mapping: `references/Adapters.md`); the Python package is only a convenience for driving the engine from a terminal. |
| Remote-agnostic integrity | Branch protection, required checks and protected `v*` tags apply across GitHub, GitLab, Bitbucket, Gitea/Forgejo and Azure DevOps; the one-commit-per-task merge is always done locally by the Reviewer, never with a host button. Built-in `forge.py` adapters give full support on GitHub (`gh`) and GitLab (`glab`), partial support on Gitea (`tea`: no `check_status`) and Azure DevOps (`az`: `list_open_prs` only; `default_branch` returns `"main"`, no `check_status`), and a stub on Bitbucket. |

## 3. What the evidence gate really refuses

The first row above is the one readers test first, so it is worth being precise.
A record is accepted only when it names a command, a revision and an observed
result. `selfcheck` will not submit a task without one, `review` will not pass a
deliverable whose evidence is stale, and `loop` will not print `STOP` while an
acceptance criterion or a required test layer is unverified. A failed run is
useful evidence too: a `--bug` fix is refused until `tests repro` has recorded the
failing run before the passing one.

That is why the team can run unattended. The gate does not ask an agent whether
it is finished; it reads the records.

## 4. Where each feature lives

| You want | Read |
|---|---|
| the recurring jobs, as transcripts | [Usage patterns](usage.md) |
| provider slots, the memory pen, resuming after a crash | [Operations](operations.md) |
| the loop, the review gate and the workspace tree | [How it works](how-it-works.md) |
| package layout and resource resolution | [Architecture](architecture.md) |
| every command and flag | [CLI reference](cli.md) |
| how this compares with other orchestrators | [Alternatives](alternatives.md) |
