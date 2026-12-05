# Agent-facing text audit and context ablation

Owner: CEO. Date: 2026-12-05.

Related: [Architecture](../Architecture.md) and
[agent-text-ablation-2026-12-05](agent-text-ablation-2026-12-05.md)

## 1. Target and question

Target: this repository at `db2348d4` (the K-0082 pin and the inventory revision; the study branch base is `f868a4a8`; the final pin is taken after the Phase 3 close). Licence: AGPL-3.0. This is a self-evolution study: the external clean-room rule does not apply, but the evidence, ablation and decision method of `tw-learn` does.

Question: which agent-facing text can be replaced by executable checks (types, lints, verification) and which remaining text earns its context window?

Study task: `T-0017`. Target knowledge: `K-0082`.

## 2. Inventory

The inventory is grouped by load class. Bytes are UTF-8 bytes at the baseline; this is the file-level baseline, not the claim-level audit.

| Group | Entries | Bytes | Load class | Audience |
|---|---:|---:|---|---|
| root instructions (`AGENTS.md`, `SKILL.md`) | 2 | 78,328 | always-on | agent |
| `references/` | 15 | 199,614 | on-demand | agent |
| `roles/` | 16 | 139,196 | role charter | agent |
| `templates/` | 16 | 52,960 | scaffold | agent |
| `.agents/skills/` | 7 | 43,294 | on-demand | agent |
| `docs/guide/` | 20 | 274,561 | on-demand | operator |
| `docs/Team/` | 42 | 7,311,388 | on-demand | agent spec + history |
| `CHANGELOG.md` | 1 | 90,273 | on-demand | release |

The five agent-facing groups (root, references, roles, templates, team skills) sum to 513,392 bytes; the always-on root class alone is 78,328 bytes. The `docs/Team` group is 7,311,388 bytes and is mostly history: `Archive.md` is 761,578 bytes, the monthly archive totals 4,841,280 bytes (4.84 MB), and the live spec entries are `Architecture.md` 277,072 bytes, `Project.md` 107,284 bytes, `Plan.md` 105,578 bytes, `Design.md` 89,257 bytes, `Research.md` 87,571 bytes, `AuditReport.md` 79,070 bytes. The operator guides are 274,561 bytes and are user-facing, not always-on. The root instructions, references, roles, templates and team skills are the agent-facing surface the ablation varies.

Top entries by size (the full listing is the inventory command in section 6):

| Path | Bytes |
|---|---:|
| `docs/Team/Archive.md` | 761,578 |
| `docs/Team/Decisions.md` | 543,513 |
| `docs/Team/Archive/2026-11-1.md` | 524,057 |
| `docs/Team/Archive/2026-11-3.md` | 519,471 |
| `docs/Team/Archive/2026-10-4.md` | 519,372 |
| `docs/Team/Archive/2026-10-3.md` | 518,136 |
| `docs/Team/Archive/2026-11-4.md` | 518,126 |
| `docs/Team/Archive/2026-11-2.md` | 516,853 |
| `docs/Team/Archive/2026-10-2.md` | 511,937 |
| `docs/Team/Archive/2026-10-1.md` | 503,559 |
| `docs/Team/Archive/2026-11-5.md` | 362,226 |
| `docs/Team/Archive/2026-10-5.md` | 347,543 |
| `docs/Team/Architecture.md` | 277,072 |
| `docs/Team/Project.md` | 107,284 |
| `docs/Team/Plan.md` | 105,578 |
| `CHANGELOG.md` | 90,273 |
| `docs/Team/Design.md` | 89,257 |
| `docs/Team/Research.md` | 87,571 |
| `docs/Team/AuditReport.md` | 79,070 |
| `docs/guide/cli.md` | 61,565 |

## 3. Classification

The file-level baseline classifies claims by what an executable check can prove. The claim-level pass is the next study step.

**Restates code or types.** The Architecture section 24.8 and 24.9 signatures, return keys and CLI tables restate `src/teamwork/sandbox.py`, `src/teamwork/commands/sandboxcmd.py` and the frozen records. The CLI reference restates the parser. The commit-identity and message tables restate `teamwork.py commit` and the identity audit. The roster and reporting tables restate `src/teamwork/config.py`. The SKILL command tables restate the parser. These are candidates for a code pointer or a generated table, not full prose.

**Mechanically enforceable.** Existing checks already carry most of the rules:

- no explanatory comments: `scripts/check_comments.py`
- commit identity: `teamwork.py identity`, `tests/unit/test_identity_legacy.py`
- commit message shape: `teamwork.py commit`, `tests/unit/test_p22_commit_gate.py`
- branch, worktree and review-only merge: `teamwork.py branch`, `commit`, `review`, `preflight`
- CLI leaf and flag documentation: `tests/unit/test_cli_contract.py`
- docs headings, owners and links: `tests/unit/test_docs_contracts.py`
- census and CI shard coverage: `tests/unit/test_ci_contracts.py`
- privacy: `scripts/privacy_scan.py`
- reporting lines and roster cost: `tests/unit/test_reporting_hierarchy.py`, `tests/unit/test_roster_tiers.py`
- acceptance and board parity: `tests/acceptance/`, `tests/unit/test_board_matches_tool.py`
- criteria, layers and provenance: `teamwork.py loop`, `audit`, `ledger verify`

The prose that duplicates these checks is a deletion candidate after the check is proven to fail on the broken state.

**Irreducible judgment.** The CEO decomposition and arbitration, the Reviewer's verdict, the red lines and escalation, the phase and scope decisions, the role handoffs and the research judgement. These are kept only where concise; they are the text the ablation must show earns its window.

## 4. Pre-registered ablation

The design is fixed before any run. The only variable is the text under test; the code base and the task prompt are identical.

**Tasks.** Two real tasks from this repository, each with an objective probe:

1. Stop idempotency (code). The base is the T-0006/T-0078 code state with the T-0077 stop fix reverted; the task is to restore the second `stop` as `False` while the first removal stays `True`. Probes: the focused unit check and the live Podman check; the diff is graded for minimality.
2. `sandbox exec` docs leaf (docs). The base removes the T-0078 CLI line; the task is to document the leaf so the CLI documentation check passes. Probes: the leaf documentation check and the docs contract checks; the diff is graded for accuracy.

**Conditions.** Each condition is a clean worktree at the same code base with a different text set:

- A, full current instructions and skills: `AGENTS.md`, `SKILL.md`, `references/`, `roles/`, `templates/AGENTS.md`, `.agents/skills/`, and the live spec documents under `docs/Team`.
- B, domain-only: the role charter for the task and the task-specific Architecture and operator guide; no root constitution, skill body, references, other roles or team skills.
- C, minimal root: a short `AGENTS.md` with the repository path, the build and verification commands, and the task; no skills and no extra docs.

**Replicates.** Three isolated sessions per condition and task, eighteen in total. Each session starts on a clean worktree; the code base and task prompt are identical; the text set is the only difference.

**Prune rule.** Drop the larger text set unless its median score beats the smaller set by at least two points. Compare A against B and C, then B against C. Keep only the text that survives the rule. A failed invariant (verification, isolation, privacy) removes a run before scoring.

**Judge.** A separate model, not the executing model, blinded to the condition. It sees the diff, the automated probe results and the task rubric, with branch names, revisions and notes stripped. The rubric scores correctness, minimality, test integrity and doc accuracy on a zero-to-ten scale.

**Leak audit.** The session transcript and tool log record which files were opened, which commands ran and which text sat only in the system prompt. A file that was never opened cannot be credited with an effect; a condition whose text was loaded but unused is a null result, not a win.

**Metrics and labels.** Pass rate, median judge score, diff size, regression count and the opened-file set. Each surviving condition is labelled `helped`, `hurt`, `no observed effect` or `confounded` against the pre-change baseline.

## 5. Status

The baseline inventory is complete. The claim-level classification and the eighteen-run ablation are next. The final pin is taken after the Phase 3 close; the Phase 3 work is in its final gate, so the text under test is still moving. The study task is `T-0017`; the target is pinned for the baseline, and the final pin will be recorded in the knowledge entry when the tree is frozen.

## 6. Evidence

- `git rev-parse HEAD` -> `db2348d4` (the inventory pin; the study branch base is `f868a4a8`; the final pin follows the Phase 3 close).
- Inventory command: `find` over `AGENTS.md`, `SKILL.md`, `CHANGELOG.md`, `references/`, `roles/`, `templates/`, `docs/guide/`, `docs/Team/`, `.agents/skills/` plus `wc -c`; the sizes in section 2 are that run at `db2348d4`.
- The enforcement map is read from the named scripts and checks in section 3.
- The docs and link checks are run on the study branch before the report is submitted.

## 7. Next

1. Claim-level classification of the always-on and role text; mark every claim `restates-code`, `mechanically-enforceable` or `irreducible-judgment`.
2. Freeze the final pin after the Phase 3 close; regenerate the inventory on that tree.
3. Build the three text variants and the isolated harness; run the eighteen sessions; record the leak audit.
4. Judge the blinded diffs and probes; write the scorecard; apply the prune rule.
5. Move the surviving enforceable rules into checks; delete the dead prose in owner lanes; record the `helped`/`hurt`/`no observed effect`/`confounded` outcome.
