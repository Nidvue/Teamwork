# Harness, loops and graphs

Owner: Architect.

Reference for the /tw skill. Loaded on demand; `SKILL.md` keeps the
operating procedure.

Related: [SKILL](../SKILL.md)

Three nested layers make a run stop needing a person:

- **a harness** owns *space*: what an agent can see, touch, remember, and prove;
- **a loop** owns *time*: how one unit verifies, retries, receives feedback, and stops;
- **a graph** owns *structure*: which steps exist, what flows on each edge, where work fans out, and where a gate stands.

Every model runs inside a loop, every loop runs inside a graph node, and the graph runs inside a harness. When a run fails, diagnose the layer before blaming or swapping the model: a missing stop rule lives in the loop, a false serial wait lives in the graph, and a readable secret or missing sensor lives in the harness.

## 1. The three-layer boundary

Separate the **brain** (model + loop), the **hands** (disposable sandbox or worktree + tools), and the **session** (append-only log in `Ledger.jsonl` and state files). The context window is working memory, never the system of record.

| Layer | Owns | Fails when |
|---|---|---|
| Harness | Files, tools, sandboxes, permissions, state files, sensors, traces | Edits escape scope, tool output floods context, decisions vanish on compaction, secrets leak |
| Loop | Checks, exact error feedback, retries, stop rules (`L0`-`L5`) | Claims done on red checks, repeats the same failing edit, weakens baseline tests, runs without exit |
| Graph | Nodes, typed edge contracts, routers, fan-out joins, gates | False dependencies serialize work, crashes duplicate side effects, untrusted prose reaches write tools |

## 2. The check is the loop

A loop is only as good as the thing waiting at the end of it. A second model
reading the first model's output without deterministic evidence is a model
grading its own homework with a friend. Rank what a gate accepts, strongest
first. `src/teamwork/grades.py` implements this ladder and the gates read it:

| Grade | What it is | Example |
|---|---|---|
| STRONG | a result a program produced | `pytest -q @rev -> 12 passed` |
| STRONG | output matches the schema | `ruff check . @rev -> exit 0` |
| STRONG | the diff stays inside the plan | `undo: revert, 3 file(s)` |
| MEDIUM | the cited source supports the claim | `docs/Team/Board.md:42` |
| MEDIUM | an independent path reaches the same answer | `TS-0006 @rev` |
| WEAK | a reviewer agent approves | a verdict with no command |
| NOISE | "looks good to me", "no errors were thrown" | refused on a pass |

Empty error logs report silence, not proof. Write the check before the task, and protect baseline tests from the actor being graded: `src/teamwork/preflight.py` classifies edits to pre-existing acceptance/integration tests by a developer, skip/xfail injections, and net `def test_` removals as `closed` on the real git diff so shell commands cannot bypass the rule.

## 3. The loop ladder and three honest exits

Climb one rung only when the rung below it is solid:

| Level | Loop | Horizon | Teamwork mechanism |
|---|---|---|---|
| `L0` | Execution loop (model -> tool -> result) | seconds | Host tool loop inside one lane |
| `L1` | Verification loop (edit -> check -> fix) | minutes | `teamwork preflight --run` and `tests run` |
| `L2` | Evaluator loop (builder -> independent judge) | minutes-hours | `teamwork review --packet` + `grades.py` |
| `L3` | Session loop (fresh context resumes from disk) | hours-days | `Runtime/Orchestrator/` state + `rejected` list |
| `L4` | Triggered loop (event/timer starts work) | days-weeks | `teamwork pulse --commit` and `swarm run` |
| `L5` | Improvement loop (traces update harness) | weeks-months | `tw-self-evolve` + `teamwork evolution check` |

Every bounded cycle needs five items: a check that says done, a round limit, a
budget, memory of past attempts (including rejected approaches), and an alert on
stall. Three honest exits end a loop: **success** (evidence passes), **budget**
(round/minute/tool cap reached), and **stall** (distance to goal stopped
shrinking for 2 consecutive retries, or two consecutive identical failure
signatures). The model saying "done" is never an honest exit.

`teamwork hunt` applies this pattern to discovery sweeps:

| Need | Command |
|---|---|
| a test that says done | a round that adds no fresh finding is dry |
| a round limit | `teamwork hunt <topic> --run '<cmd>' --rounds 6` |
| a budget | `--timeout` per round, plus the round limit |
| memory of past attempts | `Runtime/Hunt/<topic>.json`: seen **and** rejected keys |
| a person paged if it stalls | an attention item and exit 1, never a silent stop |

For execution lanes, `Runtime/Orchestrator/<role>-<T-id>.json` stores both
`rejected` dead ends (injected into planner, executor, and delta packets) and
`attempt_metrics`. Two consecutive non-shrinking retries (`c[-1] >= c[-2] >= c[-3]`
with `c[-1] > 0`) or identical failure signatures transition the task back to
`replan` (and `escalated` past `max_replans`).

## 4. The graph between the nodes

A graph has five parts: **nodes** (one job each), **edges** (typed data passing
between nodes), **state** (durable disk record), **routers** (code or model
picking the next edge with logged reasons), and **gates** (proof or human sign-off).

**Test every arrow by naming the payload that travels along it.** If you cannot
name it, delete the arrow and let both steps run in parallel. `teamwork graph`
reports how many waves each arrow costs and flags edges whose ends share no
feature, area, or tag as *unproved*. `teamwork graph --cut '<dep> <- <task>'`
measures the graph without that arrow.

| Shape | When | In this protocol |
|---|---|---|
| chain | each step reads the previous output | `deps` between two tasks, one wave per link |
| router | a cheap classifier picks short vs long path | `review_profile_for`: fast/standard/deep |
| fan-out and join | research, reviews, audits | parallel lanes joining at Reviewer |
| bounded cycle | repair until check passes, hard cap | self-check -> review fail (cap 3) / execute stall (cap 2) |

Choose the join rule before fanning out:

| Join | Semantics | Example |
|---|---|---|
| `ALL` | every branch must succeed | unit, lint, types, and security checks |
| `ANY` | first passing candidate wins | bounded multi-approach spike |
| `QUORUM` | `K` of `N` agree | tribunal sign-off (`dispute escalate`) |
| `SETTLED` | keep every result and note gaps | parallel research probes |

**Checkpoints and side effects.** Resuming after a crash or approval pause often
re-runs the interrupted step. Place irreversible side effects *after* pauses, or
make them idempotent (check for an existing PR, branch, or record before creating
another).

**Edges are security boundaries (Trifecta isolation).** Combining private data,
untrusted input, and external action lets hidden instructions exfiltrate data.
In two-phase mode, only the read-only planner reads raw `task_body` prose; the
executor receives only the validated 5-section plan contract. Because injection
can survive inside a planner-written plan, `src/teamwork/orchestrator.py`
rejects absolute paths, `..` traversal, `.git` internals, secret `.env*` files,
and ledger paths in code before executor tokens run.

## 5. Symptom-to-layer diagnostic table

| Symptom | Layer | First check / fix |
|---|---|---|
| Edits outside owned files or secrets in plan | Harness / Graph | `teamwork preflight` (`files`), `validate_plan_packet` path quarantine |
| Repeats a rejected approach after compaction | Harness | `rejected` list in `Runtime/Orchestrator/<role>-<T-id>.json` |
| Claims done on red tests or broken build | Loop | `teamwork preflight --run` (`gate`, `evidence`) |
| Edits or skips existing tests to turn green | Loop | `baseline_test_tampering` closed lane (`teamwork authorize` only) |
| Repeats identical failure without progress | Loop | 2-round stall exit -> `replan` / `teamwork hunt` |
| Steps wait on outputs they never read | Graph | `teamwork graph` / `teamwork graph --cut` |
| Monotonic bloat in rules or prompts | Harness | `teamwork harness budget` + `tw-self-evolve` decay subtraction |
| Low per-run cost hides high retry spend | Loop / Graph | `teamwork orchestrator status` (`estimated_cost_per_verified_task`) |

## 6. Where a node needs a model, and where it does not

Ask of each node: does it judge, decide, assess, or summarize? If yes, use a
model sized to the job (balanced planner for design/replan, economy executor for
bounded execution). If no, run code: merging lists, removing duplicates, sorting,
checking path boundaries, and classifying evidence have one right answer.

## 7. When a node fails, send back the unit, not the batch

| Failure | Response |
|---|---|
| tool or network blip | RETRY the same unit |
| model or source down | FALLBACK to another provider or model |
| optional branch failed | SKIP it and record why |
| output failed its check | REPAIR that unit only (`--scope '<paths>'`) |
| 2 stalled retries or 3 review fails | ESCALATE: replan or dispute, do not spin |
| budget or permission hit | STOP and wake a person |

After a fix passes, turn the cause into a check (`teamwork lesson fix <L-id> --check '<cmd>'`) so the same mistake stops costing tokens.

## 8. The gate opens by what a mistake would cost

Sort diffs by how hard they are to undo (`grades.undo_class` plus `baseline_test_tampering`):

| Class | Meaning | Gate |
|---|---|---|
| `revert` | copy fix, new test, isolated function | one revert undoes it, merge |
| `evidence` | constitution, frozen contract, build config | needs strong evidence |
| `closed` | migration/schema, payment, secret/auth, merge workflow, deleted file, baseline test tampering | stays closed until signed CEO authorization |

## 9. Who draws the graph

| Job | Graph |
|---|---|
| one-off refactor or audit | generate once, throw away after close |
| one-off migration on production data | model drafts plan; person approves plan |
| weekly low-risk job | fixed graph in the repository |
| weekly job touching money or users | fixed graph with human sign-off at the final edge |

This protocol keeps a fixed role/gate graph and computes each wave per run (`teamwork swarm run`).

## 10. Commands

```sh
teamwork.py graph                      # waves, critical path, what each arrow costs
teamwork.py graph --cut 'ceo:T-0001 <- developer:T-0002'
teamwork.py graph --check              # exit 1 on a cycle, a dangling dep, a duplicate id
teamwork.py graph --json
teamwork.py hunt '<topic>' --run '<cmd printing one finding per line>' --by <you>
teamwork.py hunt '<topic>' --reject '<dead end>' --by <you>
teamwork.py hunt '<topic>'             # what the loop already saw and threw away
teamwork.py orchestrator status        # spend, efficiency per verified task, tier routing
teamwork.py harness budget             # always-on surface byte budget
```

`--run` splits with `shlex.split` without a shell; put pipelines or redirects in a small script.

## 11. What is still a person's decision

The graph says what runs and in what order; the CEO decides whether a unit should
exist, approves closed-lane authorizations (including baseline test changes), and
approves harness or skill changes proposed by `L5` loops.

## Source

- 2026-11-13 session article (`@HoodieFade_`, "Loops & Graphs", no stable URL; empirical claims `UNVERIFIED`, rules bound to commands above).
- [akari (@akarixbt), Harness, Loop and Graph: The Three Layers Every AI Agent Runs On](https://x.com/akarixbt/status/2129927765109416007) (published 2026-12-07) - accessed 2026-12-25. Clean-room synthesis of the three-layer coordinate system, `L0`-`L5` ladder, honest exits, Trifecta edge isolation, cost-per-verified-task framing, and harness decay; third-party benchmark numbers from the essay are omitted as `UNVERIFIED`.
