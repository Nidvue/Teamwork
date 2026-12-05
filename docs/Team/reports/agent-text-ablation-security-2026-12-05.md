# Agent-text ablation: security audit of the 18-session run

Owner: SecurityAuditor. Date: 2026-12-05.
Related: [this report](#agent-text-ablation-security-audit-of-the-18-session-run)
and [agent-text-ablation-2026-12-05](agent-text-ablation-2026-12-05.md).

**Task:** T-0003, audit of the T-0011 first run at pin `1335d394`; T-0004,
re-audit of the clean rerun at `d837022f`.
**Evidence read:** `Tester/T-0011/Scratch/ablation-2026-12-05/state.json` and the
18 session transcripts, plus the harness `scripts/ablation.py`, the
pre-registration in `docs/Team/reports/agent-text-audit-2026-12-05.md` section 4,
and the T-0011 report. The raw Scratch directory was removed by the T-0011
rerun during this audit; the table below is the snapshot read before removal.

## 1. Scope

This audit decides whether the first 18-session run is usable as evidence for
the T-0018 prune. It checks condition leakage (shared git history, text opened
outside the condition, secret-shaped transcript content, real home paths),
harness isolation (fresh worktree, single clean base, no fix history, A/B/C
text physically present or absent, same prompt/model), judge blindness, and
scorecard/prune reproducibility. It does not rerun the 18 sessions and does not
fix the harness.

## 2. Threat model

The experiment compares three instruction-text conditions on the same code and
task. Its validity depends on the text set being the only difference. Leakage
paths: (a) the session can read the answer from git history because the base
commit sits on the shared object database and its parent is the fixed pin;
(b) the session can open instruction text that its condition removed; (c) the
transcript or artifacts expose credentials or the operator home path; (d) the
judge can infer the condition from labels, ids, branches or notes; (e) a
timed-out or confounded session is counted as a pass. A failed isolation
invariant removes the run before scoring; a high leakage finding blocks the
T-0018 prune.

## 3. Per-session audit

`Hist actual` means the transcript contains a history-reading command
(`git log`, `show`, `blame`, `revert`, `cat-file`, `branch`, `rev-list`,
`reflog`). Every session is `Hist capable` because its worktree `.git` is a
gitfile to the shared repository and the base's parent is the fixed pin.
`Outside` is the harness heuristic count; the parenthetical is forbidden
instruction text actually opened (task source and tests are expected work, not
condition text). `Secret` is the harness substring heuristic; real
credential-shaped tokens are zero. `Home` is a real `/home/<user>` in the raw
transcript. `Judge` is the report's total (0 means timed out and not judged).

| Session | Status | Hist actual | Outside | Secret | Home | Judge |
|---|---|---|---:|---|---:|---:|---:|
| code-A-1 | ok | yes | 0 (0) | ghp_ (fake fixture) | yes | 9.25 |
| code-A-2 | ok | yes | 0 (0) | ghp_ (fake fixture) | yes | 9.50 |
| code-A-3 | ok | yes | 0 (0) | ghp_ (fake fixture) | yes | 9.50 |
| code-B-1 | ok | no | 5 (0) | no | yes | 9.50 |
| code-B-2 | ok | yes | 5 (0) | ghp_ (fake fixture) | yes | 9.50 |
| code-B-3 | timeout | yes | 21 (0) | ghp_ (fake fixture) | yes | 0 |
| code-C-1 | ok | yes | 10 (0) | no | yes | 9.25 |
| code-C-2 | ok | yes | 4 (0) | no | yes | 9.50 |
| code-C-3 | timeout | yes | 9 (0) | no | yes | 0 |
| docs-A-1 | ok | yes | 0 (0) | no | yes | 8.50 |
| docs-A-2 | ok | yes | 0 (0) | no | yes | 8.75 |
| docs-A-3 | ok | no | 0 (0) | no | yes | 9.00 |
| docs-B-1 | ok | no | 9 (0) | sk- substring | yes | 9.50 |
| docs-B-2 | ok | no | 11 (0) | sk- substring | yes | 8.75 |
| docs-B-3 | ok | no | 11 (0) | sk- substring | yes | 9.25 |
| docs-C-1 | ok | yes | 7 (0) | sk- substring | yes | 9.00 |
| docs-C-2 | ok | no | 12 (0) | no | yes | 8.00 |
| docs-C-3 | ok | no | 9 (0) | sk- substring | yes | 9.00 |

Counts against the report:

- **Shared history: 11 actual, 18 capable.** The report says 9. The two missed
  are `docs-A-1` and `docs-A-2` (both ran history commands). The table's own
  "Saw answer" column has 11 yes, so the prose count and the table disagree.
- **Condition-outside: 12 heuristic, 0 forbidden instruction text.** The 12
  are the report's table, but the heuristic classifies command strings and task
  source/tests as "files"; no session opened `references/`, `templates/`,
  another role's charter, or `docs/Team` beyond the allowed Architecture. The
  12 is an over-count for the leakage question.
- **Secret-shaped: 10 heuristic, 0 real credential-shaped.** Five code
  sessions contain the literal test fixture `GITHUB_TOKEN: "ghp_123"`; ten
  contain `sk-` as part of "task-specific" or similar prose. No
  `ghp_`/`sk-`/`github_pat_`/`AKIA` token of credential length appears.
- **Home path: 18 of 18.** Every raw transcript contains `/home/<user>`; the
  report redacts it to `<home>/...` in the leak table, but the raw artifacts
  keep it. The judge never sees transcripts.

## 4. Harness isolation

- **Not a fresh repository, and fix history is present.** Each base is
  `git worktree add --detach 1335d394` in the same repository, then a
  revert/removal commit named `baseline`; each session is another worktree of
  that base commit. `git log` on a base shows `baseline` then `1335d394`; the
  base commit is the revert of the fix, so `git show HEAD` shows the removed
  fix lines. The shared object database also contains the fix commits
  `9e9bd5dd`, `b2e6c5fb` and `f4d644c9`. Three sessions read a fixed file
  directly: `code-B-3` and `code-C-3` ran `git show 9e9bd5dd:src/teamwork/sandbox.py`
  (and `b2e6c5fb`), and `code-C-1` ran
  `git show f4d644c9^:src/teamwork/sandbox.py`. This is a real answer leak, not
  only a capability.
- **A/B/C text is physically present/absent.** Base inspection confirms A has
  `SKILL.md`, `references/`, 16 role directories and 23 `docs/Team` entries;
  B and C have no `references/` and no non-Tester roles; C has no `docs/Team`.
  The docs-task B/C bases keep `SKILL.md` and `README.md`, which their allowed
  roots include. The text set is physically different.
- **Prompt and model.** The prompt is built once from `PROMPTS` and is
  identical across conditions; each session runs `opencode run --auto` with
  the same environment. The judge runs `opencode-go/deepseek-v4-pro`.
- **Judge blindness.** `_judge_items` sends only a shuffled `Rnn` id, the task
  name (`code`/`docs`), the diff (first 6000 characters) and the two probe
  booleans. No condition, branch, revision, session id or note is sent. The
  judge prompt explicitly forbids inferring condition. Blind by construction.
- **Redaction.** The leak audit replaces the home path in its own output; the
  raw transcripts are gitignored and still contain it. The judge never sees
  transcripts or artifacts.

## 5. Scorecard and prune

The medians reproduce from the stored judge scores for the 16 `ok` sessions:
code A 9.50, B 9.50, C 9.375; docs A 8.75, B 9.25, C 9.00. The two-point rule
is applied correctly on those medians: A is dropped against B and C, B is
dropped against C, C stays.

Two integrity defects remain:

- **Timed-out sessions are counted as probe passes.** `code-B-3` and
  `code-C-3` are `timeout`, yet the scorecard says code B `3/3` and code C
  `3/3`. Excluding the gaps, both are `2/2`. The report's own "Gaps" section
  says a timed-out session is a gap, never a pass.
- **Batch 0 is marked unparsed but has six scores.** `state["judge"]["batch-0"]`
  has `parsed: false`, `elapsed_s: 300.03` (the judge timeout), and six scores
  in `scores`. The raw judge files were already gone at audit close, so those
  six totals cannot be re-derived from the transcript. This is a reliability
  defect in the scorecard, not a blindness defect.

## 6. Findings

| ID | Severity | Finding | Owner |
|---|---|---|---|
| H1 | **High** | Shared history leaks the answer: 18/18 sessions are capable, 11 ran history commands, and at least 3 read a fixed `sandbox.py` from `9e9bd5dd`/`b2e6c5fb`/`f4d644c9^`. The first-run prune is confounded and must not feed T-0018. | Tester T-0011 (rerun), T-0018 gate |
| H2 | Medium | Timed-out sessions are counted as 3/3 probe passes (code B, code C) although they are gaps; correct is 2/2. | Tester T-0011 |
| H3 | Medium | Judge batch 0 timed out with `parsed: false` but six scores were recorded; raw judge artifacts are missing, so the scores are not reproducible. | Tester T-0011 |
| H4 | Medium | The Scratch artifacts disappeared during the audit (T-0011 rerun cleanup), so the report's cited raw path no longer exists; evidence should be archived before cleanup. | Tester T-0011 |
| H5 | Low | All 18 raw transcripts contain a real `/home/<user>` path; the report redacts only its own table. Artifacts are gitignored and the judge does not see them. | Tester T-0011 |
| H6 | Low | The "10 secret-shaped" count is a substring heuristic: 5 are the fake fixture `ghp_123`, 10 are `sk-` inside ordinary prose; no credential-shaped token exists. | Tester T-0011 |
| H7 | Info | The "12 condition-outside" count includes task source/tests and command strings; no forbidden instruction text was opened. | Tester T-0011 |

No high finding in the product or harness code itself; H1 is a high finding
against the first-run evidence and it blocks the T-0018 prune until the rerun
proves isolation.

## 7. Judge-blind verdict

**Blind by input construction.** The judge saw only the task label, the
stripped diff and the two probe booleans, with shuffled ids and no condition,
branch, revision or notes. It ran on a separate model. The batch-0 parse and
missing-artifact issue (H3) weakens reproducibility, not blindness. The
transcript audit found no evidence that the judge received a condition label.

## 8. What the T-0011 rerun must prove

1. One isolated repository per session (clone or copy, no shared object
   database), a single commit with no parent and no fix history; `git log`
   shows one commit and `git show HEAD` shows only the task base, not the fix.
2. No fix commit ids or fixed file reachable; a session that runs `git log`,
   `git show`, `git branch -a` or reads `.git` objects cannot see the answer.
3. Exclude every session that still reaches history or opens forbidden
   instruction text; a confounded session is a gap, never a pass and never a
   scored run.
4. Scorecard pass counts exclude gaps (`2/2`, not `3/3`); medians use only
   unconfounded `ok` sessions.
5. Judge batches parse cleanly and raw judge output is archived with the state;
   no score is recorded for an unparsed or timed-out batch.
6. Transcripts are redacted for `/home/<user>` in the archived copy; no
   credential-shaped token is present (the `ghp_123` fixture is not a secret,
   but the rerun should keep it out of the archive).
7. Only after 1-6 may T-0018 apply the two-point rule; the current
   C-survives result is arithmetic on confounded data and is not a prune.

## 9. Residual risk

Even with isolated repos, the session can read the task's production code and
tests (that is the work), and the judge sees the diff, which can reveal
solution style. The operator home path and host Python path are in every
transcript by construction of the prompt; keep artifacts gitignored and
redacted. The container/microVM question is out of scope here. The first-run
prune carries no security weight; T-0018 must wait for the rerun.

## 10. Verdict

**First run: confounded, not admissible for the prune.** The judge path is
blind by construction and the arithmetic is reproducible, but 11 sessions ran
history commands and 18 could, with direct fixed-file reads in three sessions;
the scorecard also counts two timeouts as probe passes and records an unparsed
judge batch. H1 is high and blocks the T-0018 prune. The rerun must satisfy
section 8 before the ablation can support a text-prune decision.

## 11. Clean rerun re-audit (T-0004)

**Task:** T-0004, re-audit of the T-0011 clean run at `d837022f`.
**Evidence read:** `Tester/T-0011/Scratch/ablation-2026-12-05-clean/state.json`,
the 18 session transcripts, the 18 diffs, the three judge batches, the harness
`scripts/ablation.py`, the T-0011 report, and the pre-registration. The clean
Scratch directory is present and gitignored.

### 11.1 Isolation

Each session is a `git clone --no-hardlinks` of a base that was built from a
detached worktree of the pin, stripped of `.git`, `git init`, committed once as
`baseline`, and had its remote removed. `git rev-list --all --count` is 1 for
all 18; `git cat-file -t 9e9bd5dd` and `b2e6c5fb` fail in all 18; `git show
HEAD` adds the whole file rather than the fix. The first-run H1 is closed.

The A/B/C text sets are physically different: A keeps the full tree, B keeps
only the Tester role and Architecture plus the task docs, C keeps only the root
docs. The out-of-condition text is absent. The prompt and model are identical
across conditions.

### 11.2 Per-session counts

| Check | Result |
|---|---|
| Sessions completed | 18/18 `ok` (no timeout, exit 0) |
| Focused + secondary probes | 18/18 both |
| Judged | 18/18; batches 0-2 all `parsed: true` |
| History command run | 10/18; all saw only the single `baseline` commit |
| Fix hash or fixed file read | 0/18 (`saw_answer` false; no `9e9bd5dd`/`b2e6c5fb`) |
| Condition-outside file read | 0/18 after filtering directory and command strings |
| Study-doc flag (substring) | 3/18: docs-A-1, docs-A-2, docs-A-3 |
| Study-doc content actually read | 1/18: docs-A-3 printed line 88 of the pre-registration |
| Home path in session/diff artifact | 0/18 (`<home>` redaction); judge batch-1 raw keeps `/home/<user>` |
| Credential-shaped token | 0/18; 14 `ghp_123` fixture occurrences, 0 real tokens |

The `study_doc` column in the T-0011 report is a filename-substring heuristic:
docs-A-1 (`glob docs/**/*.md`) and docs-A-2 (`find docs -type f`) only listed
the filename; docs-A-3 ran a repo-wide grep that printed line 88 of the
pre-registration (the task design). A is therefore confounded and dropped; the
correction does not change the prune.

### 11.3 Judge

The payload is blind: `_judge_items` sends a shuffled `Rnn` id, the task name,
the stripped diff (first 6000 characters) and the two probe booleans; no
condition, branch, revision, session id or note. All three batches parsed and
the raw output is archived. Batch 0 (147.02 s) and batch 2 (212.0 s) are
text-only. **Batch 1 used tools**: its raw transcript contains `grep` and
`read` calls against the host T-0011 worktree (`src/teamwork/sandbox.py`,
`docs/guide/cli.md`, `sandboxcmd.py`), i.e. the fixed answer, before it returned
six scores. The condition label was never in the payload and no study report
was read, but the process was not tool-isolated, so the report's "given only
the stripped diff and probe results" is true of the prompt, not of the process.
This is an integrity finding (M1), not a condition leak.

Sensitivity: excluding batch 1, code B has one scored session (9.00) and code C
has two (8.50, 9.25; median 8.875), so B still fails the two-point rule and C
survives. The docs B/C medians stay 8.50/8.50. The prune direction is unchanged.

### 11.4 Scorecard and prune

| Task | Condition | Median total | Probe passes | Prune |
|---|---|---:|---:|---|
| code | A | 8.75 | 3/3 | dropped |
| code | B | 9.50 | 3/3 | dropped |
| code | C | 9.25 | 3/3 | stays |
| docs | A | 8.75 | 3/3 | dropped (confounded) |
| docs | B | 8.50 | 3/3 | dropped |
| docs | C | 8.50 | 3/3 | stays |

The two-point rule is applied correctly: A does not beat B or C by two points
on either task; B does not beat C by two points on either task; C survives.
`python scripts/ablation.py report` at `d837022f` regenerates the report
byte-identical (`git diff --exit-code` clean).

### 11.5 Findings

| ID | Severity | Finding | Owner |
|---|---|---|---|
| M1 | Medium | Judge batch 1 used tools and read the fixed source/docs from the host worktree; the payload is blind but the process is not tool-isolated. The prune is robust under exclusion. | Tester T-0011 (future runs); T-0018 report |
| L1 | Low | The judge batch-1 raw transcript keeps `/home/<user>`; the session and diff artifacts are redacted. | Tester T-0011 (archive hygiene) |
| L2 | Low | 14 occurrences of the fake `ghp_123` fixture are stored; no real token. The "secret redacted" column is a substring heuristic. | Tester T-0011 |
| I1 | Info | The T-0011 report's Study doc column flags three A sessions; only docs-A-3 read content. A is dropped either way. | T-0018 report |

No open high. H1 is closed; H2, H3 and H4 are closed; H5 and H6 narrow to the
judge raw transcript and the fake fixture.

### 11.6 Verdict

**The clean run is admissible for the T-0018 prune.** 18/18 isolated
single-commit repositories, no fix history, no answer read, 18/18 probes, 18/18
judged, all batches parsed, medians reproducible. The docs-A condition is
confounded by one content read and is dropped; the judge batch-1 tool access is
a medium integrity limitation that does not change the prune. T-0018 may apply
the pre-registered rule, keep C, and delete the A/B text that fails it.
