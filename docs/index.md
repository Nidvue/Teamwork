# Nidvue Teamwork

Owner: Technical Writer.

Related: [Installation](guide/install.md) · [Container deployment](guide/container.md) · [Kubernetes deployment](guide/kubernetes.md) · [Quickstart](guide/quickstart.md) · [For agents](guide/for-agents.md) · [Usage patterns](guide/usage.md) · [Operations](guide/operations.md) · [How it works](guide/how-it-works.md) · [Features](guide/features.md) · [CLI reference](guide/cli.md) · [Architecture](guide/architecture.md) · [Alternatives](guide/alternatives.md) · [Roadmap](guide/roadmap.md) · [CI pipeline](guide/ci.md) · [Releases](releases.md) · [Enterprise operations](guide/enterprise.md) · [Configuration](guide/configuration.md)

Nidvue Teamwork turns one prompt into a self-organising team of AI agents that plans,
builds, tests and reviews a project until every acceptance criterion is verified.
It is a **skill for your coding agent** - not a standalone app and not a hosted
service. The stdlib-only engine and the workspace format ship inside the skill;
installing the engine as a Python package is optional.

- **Cost-aware model routing** - Two-tier orchestrator mode (`two-phase`) is on
  by default (`TEAMWORK_ORCHESTRATOR=off` opts out), pairing an available
  `balanced` planner with an `economy` executor while guarding `expensive` models
  behind explicit opt-in (`AllowExpensive`, `MaxExpensiveRuns`,
  `MaxPlannerTokenShare`). Static `teamwork model auto` routing stays
  off by default so pinned models never change without explicit demand.

## What it is

| Face | What it means |
|---|---|
| **Skill** (the product) | `SKILL.md`, `roles/`, `references/`, `templates/` and the engine in one directory, cloned into the skills directory an agent host scans (project `.agents/skills/tw/` or user `~/.agents/skills/tw/`). Hosts without a skill loader use the same protocol through `AGENTS.md`. Invoked by naming the skill in the request. |
| **Engine** (optional CLI) | `src/teamwork/`, exposing the `teamwork` console script and `python -m teamwork`. No third-party runtime dependencies. The skill runs the same engine from its own directory. It ships through three package channels - npm (`@nidvue/teamwork`), the GitHub-release wheel, and source - and the `teamwork-agents` distribution name exists but is **not yet on PyPI**, so index commands do not resolve. [Releases](releases.md) says what each channel carries. |
| **Workspace format** | Markdown and JSON under `<project>/.pi/Teamwork/Teams/<Team>/`, hidden and local; project output is committed. |

One engine backs all three; the skill is how people install and use it.

## Why

- **Run to completion.** Work ends only when every acceptance criterion has
  executed evidence, not when an agent says it is done.
- **Evidence over claims.** A task cannot reach `done` without a recorded
  command, revision and observed result.
- **Independent review.** A different role reviews every deliverable before it is
  merged; only the Reviewer may merge.
- **Parallel lanes.** Interfaces are frozen first, then developer, tester and
  designer work concurrently against the same contract.
- **Auditable by design.** Every mutation is appended to a hash-chained ledger
  (`Ledger.jsonl`) you can verify without trusting the team.
- **Built-in memory.** Role-shared short- and long-term memory, a context tree
  over every record, and a promotion rule that keeps startup reads small.
- **Real parallelism, no plugin.** `swarm run` sizes a wave from the work in hand
  and detaches one budgeted host process per lane.
- **Per-lane isolation.** A lane runs in its own container (Docker/Podman), a
  `bwrap` jail on Linux, or a local worktree. Container mode is fail-closed: if no
  backend is ready the lane fails, and `local` is never substituted.
- **Measured prose.** Documentation passes a deterministic AI-tell gate
  (`make prose`) plus a written standard for rhythm, transitions and information
  conservation.
- **Agents that talk to each other.** A prioritised, preemptible mailbox, so a
  review finding or a blocked fact reaches its owner before the next task.
- **Watchable state.** `status` and `status --json` report every instance, task,
  lane, model and progress; the bundled widget renders the same feed.

## 30-second quickstart

```console
$ mkdir my-project && cd my-project
$ mkdir -p .agents/skills && git clone --depth 1 https://github.com/Nidvue/Teamwork.git .agents/skills/tw && rm -rf .agents/skills/tw/.git
> use the tw skill: build a URL shortener with a CLI, tests and docs
```

One clone installs the skill; the prompt starts the company. The CEO writes
`AGENTS.md`, staffs the roster and opens the lanes, and `init` creates the
workspace under `.pi/Teamwork/Teams/<Team>/` without touching your tree. When you
want to see or steer the engine yourself:

```console
$ teamwork map
$ teamwork criteria add --id AC-1 --text "CLI prints the version and exits 0" --owner developer --by ceo
$ teamwork loop
```

`criteria add` records what "done" means; `loop` is the mechanical stop check and
reports `CONTINUE` until every criterion and test layer passes. Full walkthrough:
[Quickstart](guide/quickstart.md).

## Features

- 16 role charters: the 15-role org (CEO, CTO, COO, CFO, Architect, Product
  Manager, Project Manager, Designer, Developer, Tester, Release Engineer,
  Technical Writer, Data Engineer, Reviewer, Security Auditor) plus a Team Leader
  per feature.
- Role-shared memory and task queues; private per-instance workspaces, with the
  memory index and the `ctx://` tree keeping a startup read inside the cap.
- Two-stage quality gate: author self-check, then independent Reviewer verdict.
- Parallel lanes with no host plugin: `swarm run` measures the work and sizes the
  wave, then `lane start` detaches one budgeted process per unit.
- Per-lane sandboxing: `agent-container` runs one container per lane with only the
  task worktree and lane state mounted, `bwrap` is the Linux jail, and `local` is
  an explicit no-isolation choice (`docs/guide/sandbox.md`; see [Configuration](guide/configuration.md)).
- A prose gate for every document: deterministic AI-tell families, a written
  standard, and a rewrite check that keeps every number, identifier, URL and quote.
- An agent-to-agent mailbox (`message send|inbox|take|done`) whose `urgent`
  priority preempts the recipient's lane and pauses its task.
- Live state for an operator or a UI: `status`, `status --json` (schema 5) and the
  bundled widget.
- Layered tests, one owner per layer, tracked in `tests plan`.
- Hash-chained ledger with `ledger verify`, `ledger export` and `trace`.
- Coordination health with `coordination --strict`: duplicate work, echoed
  review evidence, reviewer monoculture, merge collapse and slot starvation.
- Risk-tiered review packets, a profile-aware review lease (20/40/80 min, capped)
  and `review --next` keep the Reviewer queue moving without lowering the
  evidence bar.
- Enterprise surface: `serve` HTTP control plane, `daemon`, `deploy`
  (native/k8s/helm), `PostgresStore` / `RedisLockBackend` HA backends, RBAC
  `capability` tokens, and OTLP/Prometheus metrics ([Enterprise operations](guide/enterprise.md), [Kubernetes deployment](guide/kubernetes.md)).
- Provider slot leases for concurrency caps.
- Portable runtime: CPython 3.11-3.13 on Linux, macOS and Windows.

## Documentation

| Page | Read it for |
|---|---|
| [Installation](guide/install.md) | Install the skill into the directory your agent host scans; optional engine package. |
| [Container deployment](guide/container.md) | OCI image on Linux/macOS/Windows, or a zero-install native service generated by teamwork. |
| [Kubernetes deployment](guide/kubernetes.md) | Production Helm/Kubernetes manifests, HA Postgres/Redis backends, RBAC capabilities, OTLP and DR runbook. |
| [Enterprise operations](guide/enterprise.md) | M47 control plane, `/healthz` and `/readyz` probes, metrics, SLOs, SQLite ops and security boundary. |
| [Configuration](guide/configuration.md) | Environment knobs, secrets, `teamwork.config.json`, `policy.toml`, sandbox modes and `config check`. |
| [Quickstart](guide/quickstart.md) | Bootstrap a team in an empty project and run the CEO loop. |
| [For agents](guide/for-agents.md) | The install, verify and start routine an agent follows itself. |
| [Usage patterns](guide/usage.md) | The eight recurring jobs, as trimmed real transcripts. |
| [Operations](guide/operations.md) | Provider slots, the memory pen, resume after a crash, the ledger and model routing. |
| [How it works](guide/how-it-works.md) | The loop, the review gate, the workspace tree and the repo layout. |
| [Features](guide/features.md) | Every capability in detail, and what the evidence gate refuses. |
| [CLI reference](guide/cli.md) | Every command, subcommand, flag and exit code, in five pages. |
| [CLI: records and knowledge](guide/cli-records.md) | Memory, learning, context, criteria and layered tests. |
| [CLI: review and governance](guide/cli-review.md) | Review packets, the archive, decisions, disputes and skills. |
| [CLI: feature teams and git workflow](guide/cli-workflow.md) | Features, branches, PRs, commits and hooks. |
| [CLI: audit and control](guide/cli-audit.md) | Ledger, trace, coordination, loop, model routing and scripts. |
| [Architecture](guide/architecture.md) | Package layout, resource resolution, workspace and ledger. |
| [Alternatives](guide/alternatives.md) | How this compares with other multi-agent orchestrators. |
| [Roadmap](guide/roadmap.md) | What is shipped, what is current and what is not planned. |
| [CI pipeline](guide/ci.md) | Run the full lint/test/build/docs pipeline locally. |
| [Releases](releases.md) | What a release publishes (GitHub Release, npm package, GHCR image, site), how to read the current version, and what it does not publish. |

## Repository

- Source and releases: [github.com/Nidvue/Teamwork](https://github.com/Nidvue/Teamwork)
- npm package: [@nidvue/teamwork](https://www.npmjs.com/package/@nidvue/teamwork) - accessed 2026-12-07
- README and demo: [README.md](https://github.com/Nidvue/Teamwork/blob/main/README.md)
- Contributions: [CONTRIBUTING.md](https://github.com/Nidvue/Teamwork/blob/main/CONTRIBUTING.md)
- Security policy: [SECURITY.md](https://github.com/Nidvue/Teamwork/blob/main/SECURITY.md)
- Changelog: [CHANGELOG.md](https://github.com/Nidvue/Teamwork/blob/main/CHANGELOG.md)
- License: [AGPL-3.0-or-later](https://github.com/Nidvue/Teamwork/blob/main/LICENSE)
