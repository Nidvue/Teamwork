# Agent-facing text claim classification

Owner: Architect. Date: 2026-12-05.
Related: [Architecture](../Architecture.md) and
[agent-text-ablation-2026-12-05](agent-text-ablation-2026-12-05.md).

Baseline: the T-0017 inventory at `db2348d4`, report
`docs/Team/reports/agent-text-audit-2026-12-05.md`. This report performs the
claim-level pass promised in its section 7.1. It changes no code and no frozen
contract.

## 1. Scope and counting rule

Scope is the six agent-facing groups named by T-0008:

| Group | Files | Bytes |
|---|---:|---:|
| `AGENTS.md` | 1 | 29,985 |
| `SKILL.md` | 1 | 48,343 |
| `references/` | 15 | 199,614 |
| `roles/` | 16 | 139,196 |
| `templates/AGENTS.md` | 1 | 29,104 |
| `.agents/skills/` | 7 | 43,294 |
| Total | 41 | 489,536 |

A **claim** here is one normative assertion or one row of a normative table,
grouped by section when a section repeats one rule. The tables do not sentence-tag
narrative, examples, command synopses or duplicated code comments; section 12
names what was left out. Counts are claim groups, not sentences.

Three classes:

- **restates-code** - the text duplicates a parser, type, constant, generated
  artifact or command help. The source is the authority; the prose can become a
  pointer.
- **mechanically-enforceable** - a script, test or command already fails when the
  claim is broken, or a concrete check can be added without judgement.
- **irreducible-judgment** - the claim needs a person or a model to weigh context,
  intent or competing obligations. No local check can decide it.

## 2. `AGENTS.md` (always-on, 26 claims)

| Claim group | Class | Source or check | Action |
|---|---|---|---|
| Team and reporting lines table | restates-code | `src/teamwork/config.py` `ROLE_PARENT`; `teamwork.py map`; `test_reporting_hierarchy.py` | pointer |
| Where things live | restates-code | `src/teamwork/config.py` directory constants; `test_repo_config.py` | pointer |
| Work priority: code, tests, docs | irreducible-judgment | sequencing depends on the milestone and risk | keep short |
| Throughput contract table | mechanically-enforceable | `preflight`, `review`, `commit`, `board`; `test_preflight.py`, `test_board_matches_tool.py` | keep rules, drop repeated command text |
| Context and token economy | mechanically-enforceable | `harness budget`; `test_always_on_cap_gate.py`, `test_always_on_cap_guard.py`, `test_token_budget.py`; `preflight` size warnings | keep limits |
| Intern protocol | irreducible-judgment | human-relay, least-privilege and onboarding calls need context | keep short |
| Writing standard | mechanically-enforceable | `scripts/check_prose.py`, `scripts/check_comments.py`, `teamwork.py links`, `test_docs_contracts.py` | keep, point to checks |
| Shared skills | mechanically-enforceable | `skill create/share`; `test_skill_contracts.py`, `test_skill_refresh.py` | keep deltas |
| Learning from your own work | mechanically-enforceable | `lesson add/fix`, `knowledge add`; `test_lessons.py`, `test_knowledge.py` | keep, point to `--help` |
| Recording and audit | mechanically-enforceable | `ledger verify`, `audit`, `decision add`; `test_ledger.py`, `test_audit_evidence_sources.py` | keep invariants |
| Layered tests | mechanically-enforceable | `tests add/run/repro`, `tests plan`; `test_test_records.py`, `test_criteria.py` | keep the matrix pointer |
| Two-stage quality gate | mechanically-enforceable | `selfcheck`, `review`, `preflight`; `test_preflight.py`, `test_grades.py`, `test_review_merges_on_pass.py` | keep, point to commands |
| Self-management | irreducible-judgment | CEO arbitration and escalation need authority judgement | keep short |
| Concurrency and reuse | mechanically-enforceable | `slot`, `claim`, `test_parallel_capacity.py`, `test_file_ownership.py`, `test_provider_caps.py` | keep, point to commands |
| CEO pulse | mechanically-enforceable | `pulse`, `swarm run`, `lane`; `test_scale_to_work.py`, `test_pulse_authority.py`, `test_lanes.py` | keep policy, drop command prose |
| Coordination safety | mechanically-enforceable | `coordination --strict`; `test_coordination.py`, `test_claims.py` | keep findings list |
| Decision quality and dissent | irreducible-judgment | weighing evidence and dissent is the judgement | keep short |
| Anti-hallucination rules | mechanically-enforceable | `test_grades.py`, `preflight` evidence check, `test_audit_evidence_sources.py`; `privacy_scan.py` for secrets | keep, point to checks |
| Red lines | irreducible-judgment | an action is unsafe by context, not by string; `privacy_scan.py` and `task authorize` carry the secret and closed-lane subset | keep, name the subset |
| Mandatory startup routine | mechanically-enforceable | `task next` base check; `test_claim_base.py`, `test_preflight.py` | keep |
| Task rules | mechanically-enforceable | `task next/set/claim`; `test_tasks.py`, `test_task_record_integrity.py` | keep, point to commands |
| Memory rules | mechanically-enforceable | `memory claim/contest`, `remember`; `test_memory.py`, `test_memory_lease.py` | keep, point to commands |
| Communication rules | mechanically-enforceable | `message send/inbox/take/done`; `test_messages.py`, `test_messages_bus.py` | keep, point to commands |
| Repository and file discipline | mechanically-enforceable | `clean`, `commit` LFS, `check_comments.py`; `test_hygiene.py`, `test_clean_scope.py`, `test_lfs_threshold_scope.py`, `test_no_comments.py` | keep, point to checks |
| Engineering policy | mechanically-enforceable | `test_commit_identity.py`, `test_p22_commit_gate.py`, `test_branch_start_worktree.py`, `test_typing_gate.py`, `test_names.py`; `preflight` | keep invariants, drop tables |
| Safety boundaries | irreducible-judgment | intent, authorization and external effect need judgement | keep short |

Count: restates-code 2, mechanically-enforceable 18, irreducible-judgment 6.

## 3. `SKILL.md` (always-on, 30 claims)

| Claim group | Class | Source or check | Action |
|---|---|---|---|
| Frontmatter name and description | restates-code | host skill loader and package manifest; `test_harness_surface.py` | keep, pointer |
| Contract 1, 2, 4, 5, 7, 15, 16 (voice, completion, parallelism, order, red lines, lane wars, consensus) | irreducible-judgment | competing obligations and escalation context | keep short |
| Contract 3, 9, 11, 13 (evidence, style, history, warnings) | mechanically-enforceable | `test_grades.py`, `test_preflight.py`, `test_p22_commit_gate.py`, `test_typing_gate.py` | keep, point to checks |
| Contract 6, 8, 10 (role state, minimal tree, names) | mechanically-enforceable | `test_repo_config.py`, `test_hygiene.py`, `test_names.py` | keep, point to checks |
| Contract 12, 14 (model, independence) | mechanically-enforceable | `test_model_switch_guard.py`, `test_model_auto_origin.py`, `test_coordination.py` | keep, point to checks |
| Org and reporting tree | restates-code | `config.ROLE_PARENT`, `teamwork.py map`, `test_reporting_hierarchy.py` | pointer |
| Roster tiers and startup read | restates-code | `src/teamwork/presets.py`, `test_roster_tiers.py`, `harness budget` | pointer |
| Workspace layout | restates-code | `config.py` directory constants; `test_repo_config.py` | pointer |
| Bootstrap intake and research | irreducible-judgment | judging intent and ambiguity is the CEO's call | keep short |
| Loop, 5a parity, 5b swarm | mechanically-enforceable | `loop`, `pulse`, `swarm`; `test_criteria.py`, `test_scale_to_work.py`, `test_pulse_authority.py` | keep policy |
| 5c push, CI and local certification | mechanically-enforceable | `privacy_scan.py`, `teamwork.py links`, `code-scanning`; `test_ci_contracts.py` | keep, external push right stays judgement |
| 5d any host, any git host | irreducible-judgment | portability is a design claim; `test_portability.py` and `test_protocols.py` cover the code seam, not every host | keep short |
| 5e npm install and lane display | mechanically-enforceable | `test_packaging.py`, `test_pi_package.py`, `test_opencode_status_plugin.py`, `test_pi_status_contract.py` | keep, point to package tests |
| 5f decorrelation | mechanically-enforceable | `coordination` findings; `test_coordination.py` | keep |
| 5g review queue and lease | mechanically-enforceable | `review --queue/--packet`; `test_review_fanout.py`, `test_review_throughput.py`, `test_review_merges_on_pass.py` | keep, point to commands |
| 5h verify once and credit | mechanically-enforceable | `review --credit`; `test_review_credit.py`, `test_credit_patch_id.py` | keep, point to commands |
| 5i throughput and feature check | mechanically-enforceable | `preflight`, `feature check`; `test_preflight.py`, `test_feature_teams.py`, `test_feature_independence.py` | keep |
| 5j learning | mechanically-enforceable | `lesson`, `knowledge`; `test_lessons.py`, `test_knowledge.py` | keep, point to commands |
| 5k context tree | mechanically-enforceable | `context`; `test_context.py` | keep, point to commands |
| 5l token budget | mechanically-enforceable | `harness budget`, `preflight`; `test_always_on_cap_gate.py`, `test_token_budget.py` | keep |
| 5m intern protocol | irreducible-judgment | relay and onboarding calls need context | keep short |
| 5n mailbox | mechanically-enforceable | `message`; `test_messages.py`, `test_messages_bus.py` | keep, point to commands |
| 5o loops and graph | mechanically-enforceable | `graph`, `hunt`; `test_graph.py`, `test_hunt.py` | keep, point to commands |
| Close and stop condition | mechanically-enforceable | `loop`, `audit`, `ledger verify`; `test_criteria.py`, `test_test_records.py`, `test_ledger.py` | keep, point to commands |
| Reference file table | restates-code | the files themselves; `test_docs_contracts.py` link check | generate or trim |
| `tw-learn` companion | irreducible-judgment | positioning and study method | keep short |
| Bus and claim register | mechanically-enforceable | `claim add/check`; `test_claims.py`, `test_messages_bus.py`; Architecture 18 | keep, pointer |
| Two-stage gate restated | mechanically-enforceable | `test_preflight.py`, `test_grades.py`, `test_review_merges_on_pass.py` | merge with AGENTS section |
| Self-management charter | irreducible-judgment | authority and escalation | keep short |
| Quick reference command block | restates-code | `src/teamwork/cli.py`; `test_cli_contract.py` | pointer to `--help` |

Count: restates-code 6, mechanically-enforceable 18, irreducible-judgment 6.

## 4. `references/` (on-demand, 15 claims)

| File | Class | Source or check | Action |
|---|---|---|---|
| `Adapters.md` | mechanically-enforceable | `test_harness_surface.py`, `test_hooks.py`, `test_lanes.py`; `references/Adapters.md` host mapping | keep, point to `Settings.json` |
| `AllRoles.md` | restates-code | the three blocks in `AGENTS.md`; injected by `lanes.build_packet` | delete, point to `AGENTS.md` |
| `Audit.md` | mechanically-enforceable | `audit`, `ledger verify`; `test_ledger.py`, `test_audit_evidence_sources.py` | keep |
| `Bootstrap.md` | irreducible-judgment | intake, research and staffing calls | keep short |
| `Concurrency.md` | mechanically-enforceable | `slot`, `parallel`; `test_parallel_capacity.py`, `test_provider_caps.py` | keep, point to commands |
| `Coordination.md` | mechanically-enforceable | `coordination`; `test_coordination.py` | keep |
| `Dissent.md` | irreducible-judgment | weighing dissent and framing a dispute | keep short |
| `Docs.md` | mechanically-enforceable | `test_docs_contracts.py`, `check_prose.py`, `teamwork.py links` | keep short |
| `Engineering.md` | mechanically-enforceable | `test_commit_identity.py`, `test_p22_commit_gate.py`, `test_lfs_threshold_scope.py`, `test_branch_start_worktree.py` | keep deltas, point to commit help |
| `Evidence.md` | mechanically-enforceable | `test_grades.py`, `preflight` evidence check, `privacy_scan.py`; red-line subset stays judgement | keep, name the subset |
| `Loops.md` | mechanically-enforceable | `graph`, `hunt`; `test_graph.py`, `test_hunt.py` | keep |
| `Remotes.md` | irreducible-judgment | external host settings and trust cannot be read by this repo; `code-scanning` covers the alert path | keep short |
| `Roles.md` | restates-code | `config.ROLE_PARENT`, `AGENTS.md` reporting table, `references/AllRoles.md` | pointer, keep decision rights |
| `State.md` | mechanically-enforceable | `memory`, `lesson`, `knowledge`, `context`, `message`; `test_memory_lease.py`, `test_lessons.py`, `test_knowledge.py`, `test_context.py`, `test_messages.py` | keep invariants, point to commands |
| `Testing.md` | mechanically-enforceable | `tests plan/run/repro`; `test_test_records.py`, `test_ci_contracts.py` | keep, point to commands |

Count: restates-code 2, mechanically-enforceable 10, irreducible-judgment 3.

## 5. `roles/` (16 charters)

Every charter carries a duplicated header: `Reports to`, `Owns`, `Boundaries`,
`Submitting work`. That header restates `config.ROLE_PARENT`, the `AGENTS.md`
reporting table and the one submission path. It is one restates-code group per
file, 16 groups total. The body class below is the craft guidance that remains.

| Role | Header | Body class | Check or judgement reason |
|---|---|---|---|
| CEO | restates-code | irreducible-judgment | decomposition, arbitration and priority |
| Architect | restates-code | irreducible-judgment | interface freeze and design trade-offs; `system` layer is recorded, not judged |
| CFO | restates-code | irreducible-judgment | cost model and unit economics |
| COO | restates-code | irreducible-judgment | process and risk priority |
| CTO | restates-code | irreducible-judgment | stack and standards strategy |
| Data Engineer | restates-code | mechanically-enforceable | `data` layer; `tests plan`, `test_test_records.py` |
| Designer | restates-code | irreducible-judgment | UX and visual judgement; `ui` layer records the proof |
| Developer | restates-code | mechanically-enforceable | `unit` layer, lint and types; `test_typing_gate.py`, `test_test_records.py` |
| Product Manager | restates-code | irreducible-judgment | requirements and research judgement |
| Project Manager | restates-code | mechanically-enforceable | `board`, `Plan.md`; `test_board_matches_tool.py` |
| Release Engineer | restates-code | mechanically-enforceable | `release` layer, CI checks; `test_ci_contracts.py`, `test_release_consistency.py` |
| Reviewer | restates-code | irreducible-judgment | the six-criterion verdict is judgement; `acceptance` layer records it |
| Security Auditor | restates-code | irreducible-judgment | threat framing and severity; `privacy_scan.py` carries the secret subset |
| Team Leader | restates-code | irreducible-judgment | slice and squad decomposition; `feature check` carries the rules |
| Technical Writer | restates-code | mechanically-enforceable | `docs` layer; `test_docs_contracts.py`, `teamwork.py links` |
| Tester | restates-code | mechanically-enforceable | `integration` layer; `test_test_records.py`, `tests plan` |

Count: restates-code 16 (headers), mechanically-enforceable 6, irreducible-judgment 10.

## 6. `templates/AGENTS.md` (1 claim)

| Claim | Class | Source or check | Action |
|---|---|---|---|
| The 474-line scaffold repeats the root constitution structure and most prose | restates-code | `teamwork.py agents-md`, `AGENTS.md` managed block | generate or reduce to placeholders; golden diff check to add |

The file is not byte-identical to `AGENTS.md` (29,104 B against 29,985 B), so it is
a near-duplicate, not a copy. A golden check should compare the generated managed
block with the template after placeholder substitution; no such check exists today.

Count: restates-code 1.

## 7. `.agents/skills/` (7 team skills)

| Skill | Class | Source or check | Action |
|---|---|---|---|
| `tw-brief-intake` | irreducible-judgment | intake questions and brief quality | keep short |
| `tw-ceo-audit-close` | mechanically-enforceable | `loop`, `audit`, `ledger verify`; `test_criteria.py`, `test_ledger.py` | keep, point to commands |
| `tw-decision-first` | irreducible-judgment | decision framing and falsifier choice | keep short |
| `tw-number-vet` | irreducible-judgment | judging whether a number proves the claim | keep short |
| `tw-product-manager-records` | mechanically-enforceable | `criteria`, `research`; `test_criteria.py`, `test_research_sources.py` | keep, point to commands |
| `tw-self-evolve` | mechanically-enforceable | `lesson`, `knowledge`; `test_lessons.py`, `test_knowledge.py` | keep, point to commands |
| `tw-team-designer` | irreducible-judgment | roster and seat design | keep short |

Count: mechanically-enforceable 3, irreducible-judgment 4.

## 8. Summary

| File or group | Restates-code | Mechanically-enforceable | Irreducible-judgment | Total |
|---|---:|---:|---:|---:|
| `AGENTS.md` | 2 | 18 | 6 | 26 |
| `SKILL.md` | 6 | 18 | 6 | 30 |
| `references/` | 2 | 10 | 3 | 15 |
| `roles/` (headers plus bodies) | 16 | 6 | 10 | 32 |
| `templates/AGENTS.md` | 1 | 0 | 0 | 1 |
| `.agents/skills/` | 0 | 3 | 4 | 7 |
| **Total** | **27** | **55** | **29** | **111** |

Share by class: restates-code 24%, mechanically-enforceable 50%,
irreducible-judgment 26%. The irreducible text is about 171 KB of the 489,536 B
scope, or 35%: the 10 role bodies, the six AGENTS sections, the six SKILL groups,
three references and four team skills.

## 9. Enforceable checks named

These are the checks the tables rely on. Each exists in this tree.

| Claim family | Check |
|---|---|
| no explanatory comments | `scripts/check_comments.py`, `tests/unit/test_no_comments.py` |
| prose style | `scripts/check_prose.py`, `tests/unit/test_prose_lint.py` |
| docs H1, owner, links, fences | `tests/unit/test_docs_contracts.py`, `teamwork.py links` |
| census and CI shards | `tests/unit/test_ci_contracts.py` |
| CLI leaf and flags | `tests/unit/test_cli_contract.py` |
| commit identity | `tests/unit/test_commit_identity.py`, `test_identity_legacy.py`, `teamwork.py identity` |
| commit message shape | `tests/unit/test_p22_commit_gate.py`, `teamwork.py commit` |
| branch, worktree, one commit | `tests/unit/test_branch_start_worktree.py`, `test_lane_worktree_per_task.py`, `test_worktree_isolation.py`, `preflight` |
| review and merge right | `tests/unit/test_review_merges_on_pass.py`, `test_review_merge.py`, `test_review_fanout.py` |
| evidence grades | `tests/unit/test_grades.py`, `preflight` evidence check |
| ledger and audit | `tests/unit/test_ledger.py`, `test_audit_evidence_sources.py`, `ledger verify`, `audit` |
| test layers and criteria | `tests/unit/test_test_records.py`, `test_criteria.py`, `test_traceability_matrix.py`, `tests plan` |
| lessons and knowledge | `tests/unit/test_lessons.py`, `test_knowledge.py` |
| memory leases | `tests/unit/test_memory.py`, `test_memory_lease.py` |
| mailbox and claims | `tests/unit/test_messages.py`, `test_messages_bus.py`, `test_claims.py` |
| coordination | `tests/unit/test_coordination.py`, `coordination --strict` |
| model policy | `tests/unit/test_model_switch_guard.py`, `test_model_auto_origin.py`, `test_provider_caps.py` |
| roster and reporting | `tests/unit/test_reporting_hierarchy.py`, `test_roster_tiers.py` |
| board parity | `tests/unit/test_board_matches_tool.py` |
| LFS, hygiene, names | `tests/unit/test_lfs_threshold_scope.py`, `test_hygiene.py`, `test_clean_scope.py`, `test_names.py` |
| always-on budget | `tests/unit/test_always_on_cap_gate.py`, `test_always_on_cap_guard.py`, `test_token_budget.py` |
| context tree | `tests/unit/test_context.py`, `test_context_economy.py` |
| loops and graph | `tests/unit/test_graph.py`, `test_hunt.py` |
| scale and pulse | `tests/unit/test_scale_to_work.py`, `test_pulse_authority.py`, `test_lanes.py` |
| feature rules | `tests/unit/test_feature_teams.py`, `test_feature_independence.py` |
| privacy and secrets | `scripts/privacy_scan.py`, `tests/unit/test_privacy_scan.py` |
| closed-lane authorization | `tests/unit/test_task_authorize.py` |
| typing and warnings | `tests/unit/test_typing_gate.py`, `test_ci_typecheck_gate.py` |

Checks to add, each concrete:

1. `tests/unit/test_agents_md_template.py`: render `teamwork.py agents-md` with a
   fixed roster and compare the managed block with `templates/AGENTS.md` after
   placeholder substitution; fail on drift.
2. `tests/unit/test_allroles_sync.py`: assert `references/AllRoles.md` is exactly
   the three blocks already in `AGENTS.md`; fail on a missing or extra line.
3. `tests/unit/test_role_headers.py`: parse each `roles/*.md` `Reports to` and
   `Owns` block and compare with `config.ROLE_PARENT` plus the AGENTS table.
4. `tests/unit/test_report_pointer_ratio.py` (optional): count restates-code rows
   in this report that still have prose, so the ablation can require a pointer.
   This one is a study aid, not a product gate.

## 10. Irreducible set

| Claim group | Why no check can decide it | Size |
|---|---|---|
| Work priority | the order depends on the milestone and the risk of the moment | ~1.1 KB |
| Intern protocol | relay, onboarding and least-privilege calls are contextual | ~1.7 KB |
| Self-management and escalation | authority and when to involve the user | ~1.1 KB |
| Decision quality and dissent | weighing evidence and framing a falsifier | ~2.0 KB |
| Red lines | an action is unsafe by context; only the secret and closed-lane subsets are mechanised | ~3.2 KB |
| Safety boundaries | intent, authorization and external effect | ~0.4 KB |
| SKILL contract judgment items | voice, completion, parallelism, ordering, lane wars, consensus | ~2.5 KB |
| Bootstrap intake | judging intent and ambiguity | ~12.3 KB |
| Any host, any git host | portability is a design claim beyond the tested seam | ~2.0 KB |
| `tw-learn` positioning | study method and product framing | ~2.0 KB |
| 10 role bodies | craft judgement per role | ~87 KB |
| 4 team skills | intake, decision framing, number judgement, org design | ~25 KB |
| `Remotes.md` | external host settings and trust | ~11 KB |
| `Dissent.md` | dispute framing and judgement | ~4.8 KB |

Total: 29 claim groups, about 171 KB. One-line rule: keep these only where the
ablation shows they change a verdict.

## 11. Candidate deletions and pointers

| Candidate | Bytes | Replace with |
|---|---:|---|
| `references/AllRoles.md` | 3,451 | pointer to the three `AGENTS.md` blocks |
| `templates/AGENTS.md` near-duplicate | 29,104 | generated block or placeholders only |
| `SKILL.md` org, roster, workspace, quick reference | ~8,000 | `teamwork.py map`, `--help`, `references/Roles.md` |
| `AGENTS.md` reporting, workspace, engineering tables | ~5,000 | config constants, `commit --help`, `preflight` |
| `roles/` duplicated headers | ~15,000 | generated header plus `references/Roles.md` |
| `SKILL.md` contract items already in AGENTS | ~2,000 | cross-reference, keep only deltas |
| `references/Engineering.md` identity and message tables | ~4,000 | `teamwork.py commit --help` |
| `references/State.md` command tables | ~5,000 | `--help` plus invariants |
| `references/Testing.md` coverage table | ~2,000 | `tests plan` |
| `references/Adapters.md` host mapping | ~4,000 | `Settings.json` plus adapter tests |

These are 79,555 B, 16% of the scope. The restates-code class is 27 groups; the
table lists the large ones. Do not delete a claim until its check fails on the
broken state: the T-0017 prune rule and this report both require the failure
proof first.

## 12. Unclassified and left out

- The operator guides under `docs/guide/` and the live spec under `docs/Team/`
  are outside the six groups named by T-0008.
- `templates/Docs/*`, `templates/TeamMap.md` and the prompt templates are
  scaffolds beyond `templates/AGENTS.md`; they were not claim-tagged.
- The Designer, Reviewer, CEO and Security Auditor craft paragraphs were
  classified at section level, not sentence level. A sentence that is example or
  narrative was left out rather than forced into a class.
- Host-specific behaviour in `Adapters.md` and external host settings in
  `Remotes.md` cannot be verified from this checkout; they are marked
  irreducible or left to their named tests.
- The eighteen-run ablation, judge rubric and scorecard are study design, not
  agent text; they are not classified here.

## 13. Evidence

- Scope bytes: `wc -c AGENTS.md SKILL.md templates/AGENTS.md`, plus the T-0017
  inventory for `references/`, `roles/` and `.agents/skills/`.
- Enforcement map: the named scripts and tests were read from `scripts/` and
  `tests/unit/`; every path in section 9 exists at this revision.
- Counts: the 111 groups are the rows of sections 2 to 7, with the 16 role
  headers counted separately from the 16 role bodies.
- `teamwork.py links`, `pytest -q tests/unit/test_docs_contracts.py` and
  `make ci-fast` are run at the committed revision; the command and result are in
  the commit Result and the self-check.

## 14. Handoff to the ablation

The T-0017 pre-registered ablation varies the text set; this report gives it the
claim labels and the deletion candidates. The next step is the final pin and the
eighteen runs. Until the judge scores them, a claim marked restates-code is a
**deletion candidate**, not a proven deletion: the check must fail first, and the
ablation must show the shorter set does not lose a verdict.
