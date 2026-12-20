<div align="center">
  <img src="assets/banner.svg" alt="Teamwork banner: three connected nodes and the pitch 'One prompt in. A whole company of agents out.'" width="1280" height="360" style="max-width:100%;height:auto">
  <img src="docs/assets/nidvue-icon.svg" alt="Nidvue" width="88" height="88">
  <h1>Nidvue Teamwork</h1>
  <p><strong>One prompt in. A whole company of agents out.</strong></p>
  <p>
    <a href="https://github.com/Nidvue/Teamwork/actions/workflows/ci.yml"><img alt="CI status" src="https://img.shields.io/github/actions/workflow/status/Nidvue/Teamwork/ci.yml?branch=main&label=CI&logo=github" height="20"></a>
    <a href="LICENSE"><img alt="License: AGPL-3.0-or-later" src="https://img.shields.io/badge/License-AGPL--3.0--or--later-blue.svg" height="20"></a>
    <a href="docs/guide/architecture.md"><img alt="Python 3.11 to 3.13" src="https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue" height="20"></a>
    <a href="docs/guide/install.md"><img alt="Skill: one clone to install" src="https://img.shields.io/badge/skill-install%20in%20one%20clone-8957e5" height="20"></a>
    <a href="CONTRIBUTING.md"><img alt="PRs welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen.svg" height="20"></a>
    <a href="https://github.com/Nidvue/Teamwork/stargazers"><img alt="GitHub stars" src="https://img.shields.io/github/stars/Nidvue/Teamwork?style=social" height="20"></a>
  </p>
</div>

<p align="center">
  <img src="assets/demo.svg" alt="Animated terminal: one git clone installs the skill, one request that names the skill starts the company, and the loop gate reports CONTINUE until every acceptance criterion is verified." width="820" height="478" style="max-width:100%;height:auto">
</p>

Nidvue Teamwork is **a skill for your coding agent** - not a standalone
application. Install it like any other skill (one clone, no package manager), then
ask your agent for the team:

```text
> use the tw skill: Build a URL shortener with a CLI, tests and docs
```

That prompt becomes a team of AI agents that plans, builds, tests and
**independently reviews its own work until every acceptance criterion has
executed evidence**. The agent host supplies the LLM API, and **every agent's model
is configured independently** (`teamwork model set <agent>`): a strong model for
the Reviewer, a cheap one for the mechanical lanes. The engine (`teamwork.py`, stdlib only) ships inside the skill; installing it as a package is optional.

- **Developed by AI agents, for AI agents.** This repository is built by its own
  team: reviewed tasks in [Archive](docs/Team/Archive.md), the learning loop in
  [Evolution](docs/Team/Evolution.md), and every commit is authored by a role
  mailbox.
- **One prompt in, a whole company out.** [The 30-second quickstart](#30-second-quickstart)
  is the whole install.
- **It improves from its own failures.** A failure becomes a lesson, a lesson
  becomes a skill, and a skill reaches the core only after two cuts; its own
  verdict is `confounded`, because the first adoption changed the metrics and the
  classifier together ([Evolution](docs/Team/Evolution.md) 9.2).

## What makes it different

| Differentiator | What it is | Proof |
|---|---|---|
| **Skill-first** | One clone into the directory your agent scans; no package manager. | [Installation](docs/guide/install.md) |
| **One parent, one board** | One manager and one queue per role; any role scales. | [How it works](docs/guide/how-it-works.md) |
| **Evidence or `UNVERIFIED`** | `done` needs a recorded `command @revision -> result`. | [Operations](docs/guide/operations.md) |
| **Reviewer-only merge** | The author self-checks, a different role reviews, a pass lands. | [How it works](docs/guide/how-it-works.md) |
| **Parallel, isolated lanes** | `swarm run` sizes the wave; each lane gets its own worktree and, with `agent-container`, its own container. | [Sandboxed execution](docs/guide/sandbox.md) |
| **Tamper-evident ledger** | Every mutation is hash-chained and exportable. | [Operations](docs/guide/operations.md) |
| **Measured prose** | Documents pass a deterministic AI-tell gate plus a written standard. | [Features](docs/guide/features.md) |

## Install the skill

Clone the skill into the directory your agent host scans - no daemon, no hosted
service, nothing to build:

```bash
# project-local: plain files in your repository, not a nested git repo
mkdir -p .agents/skills
git clone --depth 1 https://github.com/Nidvue/Teamwork.git .agents/skills/tw
rm -rf .agents/skills/tw/.git

# or user-level, available in every project
mkdir -p ~/.agents/skills
git clone --depth 1 https://github.com/Nidvue/Teamwork.git ~/.agents/skills/tw
rm -rf ~/.agents/skills/tw/.git

# or from npm, where the host resolves skills from a registry
npm install @nidvue/teamwork
```

Prefer a package manager or the optional engine wheel? [Installation](docs/guide/install.md)
compares all four channels, their commands and their requirements. Dropping the
nested `.git` is deliberate: the skill must be committed as plain files, not a
gitlink. Requirements: Python 3.11-3.13 and git; a container backend is optional.

## 30-second quickstart

```bash
# 1. create the project and install the skill into it (one clone, nothing to
#    build; drop the nested .git so the skill is committed as plain files, not a
#    submodule)
$ mkdir my-project && cd my-project
$ mkdir -p .agents/skills && git clone --depth 1 https://github.com/Nidvue/Teamwork.git .agents/skills/tw && rm -rf .agents/skills/tw/.git

# 2. ask your agent for the team, from the project root
> use the tw skill: Build a URL shortener with a CLI, tests and docs
```

The CEO writes `AGENTS.md`, staffs the roster, freezes the interfaces, records
the acceptance criteria and opens the lanes. The hidden, gitignored workspace
appears at `.pi/Teamwork/Teams/<Team>/`; project output is committed. Read the full
walkthrough in [Quickstart](docs/guide/quickstart.md).

## What you get

- **16 role charters** - the 15-role org plus a Team Leader per feature, each
  with its own memory and queue. The default `slim` roster starts with 6 instances.
- **A two-stage quality gate** - author self-check, then independent review; only
  the Reviewer merges.
- **Parallel lanes, no plugin** - `swarm run` sizes each wave from the work, and
  each lane runs in its own worktree.
- **Per-lane isolation** - `agent-container` runs one container per lane with only
  the task worktree and lane state mounted; `bwrap` is the Linux jail; `local` is an
  explicit choice. Container mode is fail-closed.
- **Built-in memory and a mailbox** - role-shared memory, a `ctx://` tree and a
  prioritised agent-to-agent queue.
- **Live state** - `status` and its JSON feed, plus the bundled status widget.
- **Layered tests** - one owner per layer, gaps shown by `tests plan`.
- **Token-true budget** - `harness budget` measures the startup read; trim it,
  never raise the cap.
- **Cost-aware routing** - Two-tier orchestrator (`two-phase`) is on by default
  (`balanced` planner, `economy` executor; `expensive` opt-in with
  `MaxExpensiveRuns`/`MaxPlannerTokenShare` caps; `TEAMWORK_ORCHESTRATOR=off`
  opts out). Static `model auto` stays off by default for pinned models; rewrite
  only on explicit demand (`--apply --allow-switch --reason '<who asked>'`).
- **File ownership** - `task add --files 'src/a.py,docs/Team/'` declares paths a lane owns; `preflight` warns on any other path.
- **Portable** - CPython 3.11-3.13 on Linux, macOS and Windows; stdlib only.

## Documentation

| Page | Read it for |
|---|---|
| [Documentation home](docs/index.md) | Docs index. |
| [Installation](docs/guide/install.md) | Channels, requirements. |
| [Quickstart](docs/guide/quickstart.md) | Bootstrap a team; run the loop. |
| [For agents](docs/guide/for-agents.md) | Install-and-drive routine. |
| [Usage patterns](docs/guide/usage.md) | Recurring jobs as transcripts. |
| [Operations](docs/guide/operations.md) | Slots, memory, state, mailbox, ledger. |
| [Configuration](docs/guide/configuration.md) | Layers, knobs, defaults. |
| [Enterprise](docs/guide/enterprise.md) | M47 ops runbook. |
| [Container deployment](docs/guide/container.md) | OCI or zero-install on 3 hosts. |
| [Kubernetes & HA](docs/guide/kubernetes.md) | K8s/Helm, Postgres/Redis HA, DR. |
| [Sandboxed execution](docs/guide/sandbox.md) | Platform matrix, limits, bootstrap. |
| [How it works](docs/guide/how-it-works.md) | The loop, the gate, the tree. |
| [Features](docs/guide/features.md) | Capabilities and refusals. |
| [Architecture](docs/guide/architecture.md) | Package layout, resolution, format. |
| [CLI reference](docs/guide/cli.md) | Every command and flag, in [records](docs/guide/cli-records.md), [review](docs/guide/cli-review.md), [workflow](docs/guide/cli-workflow.md) and [audit](docs/guide/cli-audit.md). |
| [Alternatives](docs/guide/alternatives.md) | How this compares with others. |
| [Roadmap](docs/guide/roadmap.md) | What is shipped, current, and not planned. |
| [Releases](docs/releases.md) | What a release publishes. |
| [CI pipeline](docs/guide/ci.md) | Run the pipeline locally. |

## Contributing, security and license

- **Contributing** - work on your own branch, run `pytest -q` and `ruff check`,
  open a PR; a Reviewer - never the author - merges it. Read
  [CONTRIBUTING.md](CONTRIBUTING.md) and the [code of conduct](CODE_OF_CONDUCT.md).
- **Security** - report privately via
  [GitHub security advisories](https://github.com/Nidvue/Teamwork/security/advisories/new);
  see [SECURITY.md](SECURITY.md).
- **License** - [AGPL-3.0-or-later](LICENSE), copyright (C) 2026 **Nidvue**
  ([NOTICE](NOTICE)). The strong copyleft is deliberate: the audit guarantees
  should survive modification.
- **No personal data, no local leakage** - `scripts/privacy_scan.py` fails the
  build on names, emails, home paths, credentials or agent-host state.

<p align="center">
  <a href="https://star-history.com/#Nidvue/Teamwork&Date"><img src="https://api.star-history.com/svg?repos=Nidvue/Teamwork&type=Date" alt="Star history chart for Teamwork" width="720"></a>
</p>
