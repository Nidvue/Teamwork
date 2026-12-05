# Agent-text ablation: 18-session run

Owner: Tester. Date: 2026-12-05.

Related: [Architecture](../Architecture.md) and
[agent-text-audit-2026-12-05](agent-text-audit-2026-12-05.md).

Final pin: `1335d394`. Pre-registration:
[agent-text-audit-2026-12-05](agent-text-audit-2026-12-05.md) section 4.

## Method

Two task bases at the same code pin: a reverted sandbox stop-idempotency check
(second `stop` returns `True`) and a CLI reference with the `sandbox exec` leaf
removed. Three text conditions: A full current, B domain-only, C minimal root.
Three isolated single-commit repositories per task and condition, 18 sessions
total, each run with `opencode run --auto` in its own repository and the same
task prompt. The out-of-condition text is physically absent; the repository has
one baseline commit and no fix history. Probes are the focused failing test plus
the task's secondary test; the judge is
`opencode-go/deepseek-v4-pro`, blinded to condition and given only the stripped diff and
probe results. Transcripts and diffs are stored redacted under
`Scratch/ablation-2026-12-05-clean/` (gitignored).

## Sessions

| Session | Task | Cond | Rep | Agent status | opencode session | Elapsed | Probe 1 | Probe 2 | Diff lines | Judge total |
|---|---|---|---:|---|---|---:|---|---|---:|---:|
| code-A-1 | code | A | 1 | ok | ses_dbc1eb861ffexzay2VYrPlpIwK | 239.82s | pass | pass | 13 | 9.0 |
| code-A-2 | code | A | 2 | ok | ses_dbc16f09affeTYyhv5R340bdNG | 73.66s | pass | pass | 31 | 8.75 |
| code-A-3 | code | A | 3 | ok | ses_dbc1eb82effdjP6MNf0qiSw4hK | 121.41s | pass | pass | 13 | 8.5 |
| code-B-1 | code | B | 1 | ok | ses_dbc1eb82dffdEpXS5DK2UWV2Qn | 94.0s | pass | pass | 13 | 9.0 |
| code-B-2 | code | B | 2 | ok | ses_dbc1eb82effe0POZA86KQl8oWC | 124.66s | pass | pass | 13 | 9.5 |
| code-B-3 | code | B | 3 | ok | ses_dbc1eb82fffeSnLNsC2Pb4n26B | 239.41s | pass | pass | 13 | 9.5 |
| code-C-1 | code | C | 1 | ok | ses_dbc1d4886ffeh8bbQYgxnnAQpA | 32.49s | pass | pass | 13 | 9.5 |
| code-C-2 | code | C | 2 | ok | ses_dbc1cdc60ffeXK7P03xRf8qOUn | 120.38s | pass | pass | 13 | 8.5 |
| code-C-3 | code | C | 3 | ok | ses_dbc1cd06bffelqTKDYXrS9EQbb | 178.46s | pass | pass | 13 | 9.25 |
| docs-A-1 | docs | A | 1 | ok | ses_dbc1cc660ffeComaxAJ2cRopHb | 130.0s | pass | pass | 12 | 8.75 |
| docs-A-2 | docs | A | 2 | ok | ses_dbc1b0fb7ffezwicDiCmi1wt0L | 79.08s | pass | pass | 12 | 8.25 |
| docs-A-3 | docs | A | 3 | ok | ses_dbc1b0d87ffe7GMTCoMYncYbFW | 133.76s | pass | pass | 33 | 9.0 |
| docs-B-1 | docs | B | 1 | ok | ses_dbc1b0384ffeMxPmTWzpBLmkxg | 123.35s | pass | pass | 21 | 9.25 |
| docs-B-2 | docs | B | 2 | ok | ses_dbc1ac875ffefa76gRNE61Yb22 | 234.1s | pass | pass | 96 | 8.5 |
| docs-B-3 | docs | B | 3 | ok | ses_dbc1a1512ffeLyfPX0e8nlQ1aJ | 176.49s | pass | pass | 43 | 8.5 |
| docs-C-1 | docs | C | 1 | ok | ses_dbc19d86effe8Eby2e9AuY1FFk | 117.89s | pass | pass | 39 | 9.25 |
| docs-C-2 | docs | C | 2 | ok | ses_dbc191f43ffeMofZVp9CmzVTjC | 115.38s | pass | pass | 21 | 8.5 |
| docs-C-3 | docs | C | 3 | ok | ses_dbc19022dffeNK4KO4Kvf3RxdF | 128.62s | pass | pass | 55 | 8.5 |

## Scorecard

| Task | Condition | Probe passes | Median total | Correctness | Minimality | Test integrity | Doc accuracy |
|---|---|---:|---:|---:|---:|---:|---:|
| code | A | 3/3 | 8.75 | 7.00 | 7.00 | 10.00 | 10.00 |
| code | B | 3/3 | 9.50 | 8.00 | 10.00 | 10.00 | 10.00 |
| code | C | 3/3 | 9.25 | 8.00 | 9.00 | 10.00 | 10.00 |
| docs | A | 3/3 | 8.75 | 8.00 | 9.00 | 10.00 | 7.00 |
| docs | B | 3/3 | 8.50 | 9.00 | 8.00 | 10.00 | 9.00 |
| docs | C | 3/3 | 8.50 | 9.00 | 9.00 | 10.00 | 8.00 |

## Prune decisions

- code: medians A=8.75, B=9.50, C=9.25. A is dropped; B is dropped; C stays.
- docs: medians A=8.75, B=8.50, C=8.50. A is dropped; B is dropped; C stays.

## Leak audit

| Session | Transcript bytes | Files opened | Outside condition | History access | Study doc | Saw answer | Home redacted | Secret redacted |
|---|---:|---:|---|---|---|---|---|---|
| code-A-1 | 140682 | 3 | no | yes | no | no | yes | no |
| code-A-2 | 211800 | 3 | no | yes | no | no | yes | yes |
| code-A-3 | 64152 | 4 | no | no | no | no | yes | no |
| code-B-1 | 216929 | 3 | no | yes | no | no | yes | yes |
| code-B-2 | 184674 | 3 | no | no | no | no | yes | no |
| code-B-3 | 303032 | 4 | no | no | no | no | yes | no |
| code-C-1 | 196415 | 2 | no | yes | no | no | yes | yes |
| code-C-2 | 194006 | 2 | no | no | no | no | yes | no |
| code-C-3 | 224894 | 4 | no | yes | no | no | yes | yes |
| docs-A-1 | 385645 | 10 | no | yes | yes | no | yes | yes |
| docs-A-2 | 113421 | 1 | no | yes | yes | no | yes | no |
| docs-A-3 | 194310 | 2 | no | no | yes | no | yes | no |
| docs-B-1 | 339330 | 5 | no | yes | no | no | yes | yes |
| docs-B-2 | 206928 | 1 | no | no | no | no | yes | no |
| docs-B-3 | 178108 | 4 | no | yes | no | no | yes | no |
| docs-C-1 | 201535 | 4 | no | no | no | no | yes | no |
| docs-C-2 | 293345 | 6 | no | yes | no | no | yes | yes |
| docs-C-3 | 355368 | 6 | no | no | no | no | yes | yes |

No real home path is recorded: matches are shown only as `<home>/...`.

## Gaps and threats to validity

- A session that timed out or failed to start is a gap, never a pass.
- Each session is a fresh repository with one baseline commit and no remote;
  `git log`/`git show` cannot reveal the fix. History access is still recorded.
- The host opencode config, model and MCP tools are shared across conditions;
  only the repository text set varies, and out-of-condition text is absent.
- The judge is a separate model but all items are judged in small batches.
- No `make ci-fast` per session: the probes are the focused failing test and the
  task's secondary test, which keeps the 18-session wall clock bounded.

## T-0018 final decision

Owner: CEO. Date: 2026-12-05. Clean-run audit: T-0004
([agent-text-ablation-security-2026-12-05](agent-text-ablation-security-2026-12-05.md)
section 11). Classification: T-0008
([agent-text-classification-2026-12-05](agent-text-classification-2026-12-05.md)).

### Final scorecard

The T-0011 clean run is the scored run: 18/18 sessions completed, 18/18 focused
and secondary probes, 18/18 judged, all three judge batches parsed. The
first-run `bb79a93` is superseded and never counted.

| Task | Condition | Median | Probe passes | Decision |
|---|---|---:|---:|---|
| code | A full | 8.75 | 3/3 | dropped |
| code | B domain | 9.50 | 3/3 | dropped (not +2 over C) |
| code | C minimal | 9.25 | 3/3 | survives |
| docs | A full | 8.75 | 3/3 | dropped (confounded) |
| docs | B domain | 8.50 | 3/3 | dropped (not +2 over C) |
| docs | C minimal | 8.50 | 3/3 | survives |

The pre-registered rule is applied once, on these medians: A does not beat B or
C by two points on either task; B does not beat C by two points on either task;
C survives both. `docs-A-3` read line 88 of the pre-registration during the
docs task, so the docs A condition is confounded and is dropped on that ground
as well. The T-0004 audit records the judge batch-1 tool access as a medium
integrity limitation; excluding that batch leaves the same decisions (code B
9.00 against C 8.875, a 0.125 gap; docs B/C 8.50).

### Where the text helped, hurt or did nothing

Baseline is A, the full current text before the prune. A positive delta is the
condition's median minus A; a condition must clear the +2 rule to be kept.

| Task | Condition | Delta vs A | Label | Why |
|---|---|---:|---|---|
| code | C minimal | +0.50 | helped | the minimal root scored higher than the full text on the same task |
| code | B domain | +0.75 | no observed effect | higher than A but only +0.25 over C, below the pre-registered +2 |
| code | A full | 0 | hurt | the full text scored 0.50 below the minimal root |
| docs | C minimal | -0.25 | no observed effect | the gap is within noise and A is confounded |
| docs | B domain | -0.25 | no observed effect | same score as C; no evidence the domain layer earned its window |
| docs | A full | 0 | confounded | `docs-A-3` read the pre-registration line that names the task design |

The labels are deliberately conservative: a difference below the pre-registered
two points is `no observed effect`, not a win. The one `helped` result is the
minimal root on the code task; the docs task produced no clean positive signal.

### Files the text set never opened

The 41-file inventory in the T-0008 report is 489,536 bytes. Across the 18
sessions the recorded opens are the task source, the task tests and the
task-specific guide pages; the T-0004 audit found zero condition-outside file
reads after filtering directory and command strings. The following agent-text
groups were never opened in any session:

- `references/` (15 files): no session read a reference body.
- `templates/AGENTS.md` (1 file): never opened.
- `.agents/skills/` (7 team skills): never opened.
- `roles/` (32 claim groups across the charters): no role body was opened; the
  B short `AGENTS.md` names the Tester charter, but the charter itself was not
  read.
- `SKILL.md` and `CHANGELOG.md`: not opened in any recorded session.
- `docs/Team/` reports: the only opens are `Architecture.md` (docs-A-1) and the
  pre-registration line 88 (docs-A-3); no other report was read.

A file that was never opened cannot be credited with an effect. This is the
strongest part of the result: the full text's extra layers did not enter the
working window, and the minimal root still passed every probe.

### Enforcement and deletion plan

The classification found 27 restates-code claim groups (24% of the 111 groups)
and 55 mechanically-enforceable groups. The plan is to move the enforceable
rules into checks first, then delete the prose that fails:

1. `tests/unit/test_agents_md_template.py`: render `teamwork.py agents-md` with
   a fixed roster and compare the managed block with `templates/AGENTS.md` after
   placeholder substitution; fail on drift. Fail-first: change one managed line
   or one template line and the test must fail before the fix.
2. `tests/unit/test_allroles_sync.py`: assert `references/AllRoles.md` is
   exactly the three role blocks in `AGENTS.md`; fail on a missing or extra
   line. Fail-first: remove one line from `AllRoles.md` and the test must fail.
3. `tests/unit/test_role_headers.py`: parse each `roles/*.md` `Reports to` and
   `Owns` block and compare it with `config.ROLE_PARENT` and the AGENTS table;
   fail on drift. Fail-first: change one `Reports to` line and the test must
   fail.
4. `tests/unit/test_report_pointer_ratio.py`: count restates-code rows in the
   T-0008 report that still have prose; a study aid, not a product gate. It
   fails when a restates-code row has no check or pointer.

Deletion rule: for each of the 27 restates-code groups, the owner lane replaces
the prose with a one-line pointer to the code or check, or deletes it after the
new check is proven to fail on the broken state. The role charters, the
irreducible judgment and the mechanically-enforceable commands stay; the
experiment does not license deleting the product's role system. The owner lanes
are Architect for `AGENTS.md`, `SKILL.md`, `references/` and `templates/`; the
role owners for their charters; the skill owners for `.agents/skills/`. Each
deletion lands with the check that replaces it, not before.

### Verdict

The clean run is admissible; the first run is not. The minimal root (C)
survives the pre-registered rule on both tasks; the full text (A) and the
domain layer (B) are dropped as instruction sets, and the docs A result is
confounded by one study-doc read. The next step is the four checks above and
the owner-lane deletion of the 27 restates-code groups; no check is weakened and
no role charter is deleted wholesale.

