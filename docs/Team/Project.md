# PROJECT - Teamwork

Owner: CEO. Single source of truth for *what done means*. No task closes without
mapping to an acceptance criterion here.

Related: [Plan](Plan.md) · [Board](Board.md) · [Architecture](Architecture.md) · [Decisions](Decisions.md) · [Research](Research.md) · [Design](Design.md) · [Risks](Risks.md) · [Costs](Costs.md) · [Release](Release.md) · [Archive](Archive.md) · [AuditReport](AuditReport.md) · [M9Acceptance](M9Acceptance.md) | [Throughput](Throughput.md) · [Evolution](Evolution.md) · [Memory](Memory.md)

## Brief (M26 - systematic review)

Intake record P-0002 (verbatim prompt, two research rounds, enhanced prompt) is
in the team tree; the ten parts below are its human view. This milestone is
history: the `refresh`/`sync_skill` commands it mentions were retired in M27
(decision D-20261124-CEO-5).

### Original prompt (verbatim)

- 2026-11-24 — `@tw run a comprehensive and systematic review of the project and fix issues`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Find and fix every evidence-backed defect in the project at HEAD, with no gate weakened. |
| 2 | User and job | The owner asks for an independent systematic pass; the team's own gates already report STOP, so value is in what they do not cover. Good = a finding list with evidence and merged fixes. |
| 3 | Deliverables | Findings table; one fix branch per confirmed issue with a fail-to-pass repro and Reviewer verdict; re-verified AC-5..AC-8; this brief and its decision record; synced installed skills. |
| 4 | Acceptance criteria | AC-5 full gate battery at final HEAD; AC-6 installed skill in sync; AC-7 every finding fixed+merged or closed by a recorded decision; AC-8 loop STOP with audit at zero problems. |
| 5 | Non-goals | No new features, no engine redesign, no gate weakening, no external or network actions, no history rewrite. |
| 6 | Constraints and invariants | stdlib-only runtime; Python >= 3.11; two-stage gate; Reviewer-only merge; no secrets; lane work on its own branch. |
| 7 | Interfaces to freeze | The CLI surface and record schemas are already frozen in `Architecture.md`; this brief adds no new interface. |
| 8 | Lanes | Four read-only review lanes (Architect, Developer, Tester, Security Auditor) fan out in parallel; fix lanes are created per confirmed finding; Reviewer lanes own the verdict. |
| 9 | Unknowns and assumptions | "The project" = this checkout plus its installed skill copies (owner: ceo; settled by `refresh --check`). "Issues" = defects with executed evidence, not style preferences. |
| 10 | Evidence plan | Tester runs the gates (AC-5); Release Engineer syncs the installed skill (AC-6); Reviewer verifies each fix (AC-7); CEO reads `loop` and `audit` (AC-8). |

## Brief (M27 - npm-only install/update)

Intake record P-0004 (verbatim prompt, two research rounds, enhanced prompt) is
in the team tree; the ten parts below are its human view.

### Original prompt (verbatim)

- 2026-11-24 — `@tw completely remove the repo sync function from teamwork since that we install and update them mainly through npm`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | No git-checkout-to-installed-skill sync function remains in the shipped product at HEAD. |
| 2 | User and job | The owner installs and updates the skill mainly through npm; a second mirror-from-checkout path is stale surface. Good = one update path, documented, with all gates green. |
| 3 | Deliverables | Deleted `scripts/sync_skill.py`, `refresh` command and `bundle.py` mirroring; rewritten tests, docs, Makefile and team records; npm package ships the companion skill; re-exported manifest and final report. |
| 4 | Acceptance criteria | AC-9 no sync implementation or reference remains; AC-10 npm install/update is the documented path and packaging proves it; AC-2/AC-5 reworded around the remaining gates; AC-8 loop STOP with audit at zero. |
| 5 | Non-goals | No new features, no history rewrite, no weakening or deletion of a gate (the lane-display check is replaced by `ui status`, not dropped), no external publish. |
| 6 | Constraints and invariants | stdlib-only runtime; Python >= 3.11; two-stage gate; Reviewer-only merge; deletion requires a recorded CEO authorization; no secrets. |
| 7 | Interfaces to freeze | The CLI surface minus `refresh` is frozen in `Architecture.md` by the Architect lane before doc/tests land; no new command added. |
| 8 | Lanes | Lane A removes implementation; Lane B refactors shared packaging and `ui`; Lane C rewrites tests; Lane D rewrites docs; CEO updates criteria; Reviewer lanes own verdicts. |
| 9 | Unknowns and assumptions | "Repo sync" = every checkout-to-skills-dir mirror, including `refresh` and `bundle.py` helpers (owner: ceo; settled by the file:line inventory). npm stays the update path; `ui status` stays as the separate host-extension gate. |
| 10 | Evidence plan | Developer runs focused suites; Tester runs the full gate battery and release consistency; Reviewer verdicts each deliverable; CEO reads `loop` and `audit`. |

## Brief (M28 - pi-only agent-state display)

Intake record P-0006 (verbatim prompt, two research rounds, enhanced prompt) is
in the team tree; the ten parts below are its human view.

### Original prompt (verbatim)

- 2026-11-24 — `@tw display only the pi agent state rendering for pi agent when then skill is running in the pi agent no other agents like opencode for example`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The live agent-state widget is installed, registered and rendered only when the running host is pi. |
| 2 | User and job | The owner runs this skill in several agent hosts but wants the status display only in pi; good = no widget or registration in opencode/claude/unknown, unchanged pi behaviour. |
| 3 | Deliverables | Host gate in `init`/`ensure` and `cmd_ui install`; defensive guards in `extensions/tw-status.ts` and `teamwork-bus.ts`; rewritten tests for pi/opencode/unknown and the `TEAMWORK_AGENT_HOST` override; corrected docs. |
| 4 | Acceptance criteria | AC-11 the display auto-install/registration is pi-only and proven by tests; AC-12 docs state pi-only and the corrected status payload; AC-2/AC-5 remain green; AC-8 loop STOP. |
| 5 | Non-goals | No change to CLI status text output, no new command, no history rewrite, no external publish. |
| 6 | Constraints and invariants | stdlib-only runtime; Python >= 3.11; `ui status` stays read-only everywhere; two-stage gate; Reviewer-only merge. |
| 7 | Interfaces to freeze | `detect_agent_host()` values (`pi`/`opencode`/`unknown`) and the `TEAMWORK_AGENT_HOST` override are the frozen contract; no new CLI flag. |
| 8 | Lanes | Developer gates engine/ensure and rewrites tests; Developer-2 guards the two pi extensions; Architect corrects docs; Reviewer lanes own verdicts. |
| 9 | Unknowns and assumptions | "Display" = widget and its auto-registration, not CLI command output (owner: ceo; settled by the explore inventory). Outside pi, auto-install is skipped with a clear line and explicit `ui install` is refused; `ui status` stays available. |
| 10 | Evidence plan | Developer runs focused tests; Tester runs the full gate battery; Reviewer verdicts each deliverable; CEO verifies criteria and closes. |

## Brief (M29 - release 1.7.0)

Intake record P-0008 (verbatim prompt, two research rounds, enhanced prompt) is
in the team tree. The user chose version **1.7.0** and channels **GitHub + npm**.

### Original prompt (verbatim)

- 2026-11-24 — `@tw release a new version`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Version 1.7.0 is published to GitHub and npm from the verified HEAD with CI green on the tagged SHA. |
| 2 | User and job | The owner wants the accumulated changes shipped; good = a published tag, Release assets and npm package with reproducible evidence. |
| 3 | Deliverables | Version/changelog/citation bump commit, release gate evidence, pushed `main`, pushed `v1.7.0`, GitHub Release, npm package, post-tag `1.7.1` follow-up task. <!-- release-consistency: illustrative --> |
| 4 | Acceptance criteria | AC-13 bump and offline consistency; AC-14 all release gates green; AC-15 push + CI + tag + Release; AC-16 npm published or blocker recorded. |
| 5 | Non-goals | No PyPI publish, no history rewrite, no force-push, no tag move/delete. |
| 6 | Constraints and invariants | CEO tags; only Release Engineer pushes; npm auth via CI OIDC (no local login); protected `v*` tags; no credential read or storage. |
| 7 | Interfaces to freeze | `version.py:9` is the single version source; `v1.7.0` names exactly the CI-green SHA; the published npm name is `@nidvue/teamwork`. <!-- release-consistency: illustrative --> |
| 8 | Lanes | Developer bumps version/citation/changelog in one commit; Tester runs release gates; Reviewer verdicts; Release Engineer pushes; CEO tags. |
| 9 | Unknowns and assumptions | npm Trusted Publisher is assumed configured on npmjs.com (owner: ceo); if the npm job fails on auth, GitHub still ships and npm is reported blocked. R2 needs a `1.7.1` bump immediately after the tag. |
| 10 | Evidence plan | `check_release_consistency`, `make release-check`, `gh run list`, `gh release view`, `npm view` provide the publish evidence. |

## Brief (M30 - OpenCode display)

Intake record P-0010 (verbatim prompt, two research rounds, enhanced prompt) is
in the team tree. The user chose to implement an OpenCode agent-state display.
**Superseded by M31 / P-0011:** the chosen surface is a pi-style status/footer
line, not the right sidebar (decision D-20261125-CEO-2). AC-17 was reworded
accordingly; T-0023's plugin was redirected before merge.

### Original prompt (verbatim)

- 2026-11-25 — `@tw if we detect that the running agent harness is opencode, can we render the agent state in the side bar panel on the right hand side of opencode`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | OpenCode renders the Teamwork agent state in its right-hand sidebar when it is the detected host. |
| 2 | User and job | The owner runs the skill in OpenCode and wants the live wave there, as in pi; good = a visible, correct panel with no change to other hosts. |
| 3 | Deliverables | New OpenCode TUI plugin, host-aware install gate, tests including a real v2.3.0 load check, docs and a decision superseding pi-only. <!-- release-consistency: illustrative --> |
| 4 | Acceptance criteria | AC-17 plugin renders `status --json` into `sidebar.content`; AC-18 host gate and per-host targets; AC-19 docs/tests/gates green. |
| 5 | Non-goals | No `session.panel`, no change to the feed schema, no widget on unsupported hosts, no new version release. |
| 6 | Constraints and invariants | stdlib-only engine; pinned plugin dependencies; two-stage gate; Reviewer-only merge; no credential read. |
| 7 | Interfaces to freeze | `status --json` schema 5 and the OpenCode `sidebar.content` slot are the two frozen contracts; `TEAMWORK_AGENT_HOST` remains the override. |
| 8 | Lanes | Developer builds and validates the plugin; Developer-2 widens the host gate; Architect updates docs; Reviewer verdicts each. |
| 9 | Unknowns and assumptions | Local plugin types are v1.18.28 while the CLI is v2.3.0 (owner: ceo); the exact v2 authoring signature must be proved by a minimal plugin before it is shipped. <!-- release-consistency: illustrative --> |
| 10 | Evidence plan | Plugin load/render probe, focused and full pytest, `ui status` host matrix, links/lint and release consistency provide the evidence. |

## Brief (M32 - P0 enterprise compliance)

Intake records P-0008 (verbatim prompt, two research rounds) and P-0009 (final
scoped prompt) are in the team tree. Q-0001 was answered with option 1: P0 only.
The full verbatim prompt is kept in `.pi/Teamwork/Teams/Teamwork/Prompt.md`
(P-0008); the one-line original below is the same text the brief decomposes.

### Original prompt (verbatim)

- 2026-11-29 — `@tw 按照以下的计划和方案对当前项目进行修改：… P0（立即可做 / 扫清企业红线）…` (full text: P-0008; exact scope: P-0009)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The four P0 deliverables ship with blocking gates and all existing verified criteria still green at the merged revision. |
| 2 | User and job | The owner wants enterprise red lines cleared without breaking the shipped tool; good = mypy and SPDX actually block, the generic engine carries no self-repo hardcoding, and the two growing records are sharded without losing evidence. |
| 3 | Deliverables | `.github/workflows/ci.yml` blocking typecheck; SPDX consistency rule in `scripts/check_release_consistency.py`; repo-level config for identity domain and `SCAN_ROUTE`; `docs/Team/Archive/<YYYY-MM>-<n>.md` shards + keyed index in `docs/Team/Archive.md`; role `TaskArchive.md` shards; `TEAMWORK_OFFLINE` opt-out additive to `TEAMWORK_STAR_ONCE`; tests and docs for each. |
| 4 | Acceptance criteria | AC-P0-1 mypy blocks; AC-P0-2 one SPDX id across six surfaces; AC-P0-3 generic engine has no self-repo domain/route; AC-P0-4 archive sharded with every entry resolvable by (id, month, segment); AC-P0-5 task evidence sharded with all ids preserved; AC-P0-6 offline switch suppresses external calls without changing default; AC-P0-7 all layers + full battery + CI green; AC-P0-8 loop STOP, audit/links/ledger clean, main synced. |
| 5 | Non-goals | P1 excluded: engine.py four-layer split; sqlite3 WAL/FTS5; privacy_scan in-sourcing; HMAC capability tokens and signed ledger. P2 excluded: native MCP server and daemon; declarative roles/policy-as-code; ForgeProvider and SARIF import; container sandbox; OpenTelemetry and token-cost circuit breaker; PostgreSQL/Redis coordination backends. Also excluded: AGPL dual licensing, autostar deletion, AC-STAR rewrite, fail-closed config (D-20261129-CEO), history rewrite, external publish. |
| 6 | Constraints and invariants | stdlib-only runtime; Python >= 3.11; two-stage gate; Reviewer-only merge; one task one worktree; no gate weakened or deleted; no secret; the archive remains Git-auditable Source of Truth. |
| 7 | Interfaces to freeze | ADR D-20261102-Architect-ADR: shards at `docs/Team/Archive/<YYYY-MM>-<n>.md`, rolled at 512 KiB or 200 entries, index keyed by (id, month, segment), `merge_record_paths` resolves the segment, and the three path-keyed readers (`strip_quoted_evidence`, `privacy_scan` path list, `HISTORICAL_RECORDS`) move with it. Frozen by Architect before any lane starts. |
| 8 | Lanes | A: CI typecheck (`ci.yml`, workflow test); B: SPDX gate (`check_release_consistency.py`, gate test); C: config externalisation (`config.py`, repo config, config test); D: archive sharding engine + migration + path-keyed readers; E: TaskQueue/TaskArchive sharding; F: offline switch. Tester owns integration; two Reviewers own verdicts. Interfaces from lane D are frozen by Architect first. |
| 9 | Unknowns and assumptions | Month attribution for entries without a date is assumed derivable from the enclosing merge record (owner: architect; settled by the ADR probe); `TaskArchive.md` follows the same 512 KiB roll as the archive (owner: architect); `TEAMWORK_OFFLINE` also gates code-scanning API calls, not only star (owner: ceo; settled by an additive-env test). |
| 10 | Evidence plan | Developer runs focused unit layers; Tester runs integration + full battery and certifies CI on the pushed SHA; Reviewer verdicts each deliverable with `--credit`; CEO reads `criteria`, `tests plan`, `coordination --strict`, `audit`, `links`, `ledger verify`, `loop` at the merged head. |

## Brief (M33 - fast local test runtime)

Intake records P-0011 (verbatim prompt, two research rounds, enhanced prompt) is
in the team tree. The user asked for four permanent speed fixes and one drop-in
command shape. M32 is closed before this milestone starts.

### Original prompt (verbatim)

- 2026-11-29 — `@tw 1. Immediate Drop-In Optimization (~8+ min → 29.8s, or < 2s targeted) ... 2. Permanent Repo Fixes ...` (full text: P-0011)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The local fast-suite wall clock drops with measured before/after numbers and no test, gate or CI coverage removed. |
| 2 | User and job | The owner runs preflight on every lane and wants the 24-core host used; good = a fast inner loop, the same green suite, and an honest measurement. |
| 3 | Deliverables | `Makefile` `test-fast`/`test-scope` use `-n auto --dist worksteal`; `tests/conftest.py` sets `TEAMWORK_STAR_ONCE=0` with explicit override in `tests/unit/test_autostar.py`; `tests/unit/test_traceability_matrix.py` slow marker; a recorded decision on the archive optimization. |
| 4 | Acceptance criteria | AC-M33-1 xdist fast suite green with measured before/after; AC-M33-2 offline default in fixtures, explicit override keeps AC-STAR-3/4/5; AC-M33-3 archive test optimization measured and accepted or rejected with evidence; AC-M33-4 slow marker keeps CI and preflight coverage; AC-M33-5 all M32 criteria stay green, gates and loop clean. |
| 5 | Non-goals | No gate weakened or deleted, no test deleted, no engine redesign, no external publish, no history rewrite, no AGPL/license change. |
| 6 | Constraints and invariants | stdlib-only runtime; pytest-xdist is dev-only; two-stage gate; Reviewer-only merge; one task one worktree; AC-STAR-* remain verified. |
| 7 | Interfaces to freeze | `Makefile` `test-fast`/`test-scope` pytest argument shape; `TEAMWORK_STAR_ONCE` fixture default; `@pytest.mark.slow` semantics (preflight excludes, CI full matrix includes). Frozen by Architect in Architecture.md section 20. |
| 8 | Lanes | A: Makefile xdist (ReleaseEngineer); B: conftest offline default (Developer); C: traceability slow marker + measurement ruling (Developer-2); Tester certifies full suite and CI; Reviewers own verdicts. |
| 9 | Unknowns and assumptions | The 16.5s archive-test measurement is assumed obsolete after M32 sharding; owner Architect, settled by the measured 3.96s module run in P-0011 round 2. The 12.0s traceability test measured 10.31s here; the marker is justified by cost, not by failure. |
| 10 | Evidence plan | Wall-clock before/after with the same command, focused and full suite runs by their owning layers, CI on the pushed revision, Reviewer verdicts, CEO reads loop/audit/links/ledger. |

## Brief (M34 - SQLite FTS5 retrieval index)

Intake record P-0013 ("finish the rest") activates the P1/P2 roadmap queued in
K-0033. This milestone delivers the first P1 foundation: a rebuildable local
full-text index using only the Python standard library.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` (scope resolution: P1+P2 from K-0032/0033)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | recall/knowledge/context searches use a rebuildable SQLite FTS5 index over the existing Git-auditable records. |
| 2 | User and job | The owner wants enterprise-scale retrieval without a third-party runtime dependency; good = faster search and byte-identical answers to the file-scan path. |
| 3 | Deliverables | `src/teamwork/searchindex.py`, `teamwork index rebuild|query|status`, `Runtime/search.sqlite`, tests and docs. |
| 4 | Acceptance criteria | AC-M34-1 stdlib-only sqlite3 + FTS5; AC-M34-2 index rebuildable from Markdown/JSONL with no data loss; AC-M34-3 FTS5 results equal the current scan results on a fixture; AC-M34-4 source files remain the source of truth and all gates stay green. |
| 5 | Non-goals | No runtime state migration into SQLite yet, no capability tokens, no MCP, no engine split, no license change, no autostar removal. |
| 6 | Constraints and invariants | stdlib-only; Python >= 3.11; Markdown/JSONL is Source of Truth; SQLite is a disposable materialized index; two-stage gate; Reviewer-only merge. |
| 7 | Interfaces to freeze | Architecture.md section 21: index location, schema, `rebuild`/`query`/`status` command surface and the equivalence rule. |
| 8 | Lanes | Developer builds the module and unit tests; Architect freezes the interface; Tester certifies integration and equivalence; Reviewers verdict. |
| 9 | Unknowns and assumptions | FTS5 availability is assumed in the supported Python builds (owner: architect; settled by a build-time probe with a file-scan fallback). |
| 10 | Evidence plan | Developer runs unit layer; Tester runs integration and full suite; CEO reads criteria, tests plan, loop, audit, links, ledger. |

## Brief (M35 - engine split, task family)

The user chose "continue milestone-by-milestone" (prompt P-0014). ADR
D-20261102-Architect-ADR freezes one command family per PR. This milestone
moves the first family, `task`, out of `engine.py` without changing the CLI.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `task` command family lives in `src/teamwork/commands/task.py` with byte-identical CLI behaviour. |
| 2 | User and job | The owner wants merge conflicts bounded to one module; good = a smaller engine.py and no CLI change. |
| 3 | Deliverables | `src/teamwork/commands/task.py`, engine re-exports, tests proving command parity. |
| 4 | Acceptance criteria | AC-M35-1 family moved and re-exported; AC-M35-2 CLI and traceability contracts unchanged; AC-M35-3 no circular import at module import time; AC-M35-4 all prior criteria and gates green. |
| 5 | Non-goals | No other command family moved, no interface change, no new command, no gate weakened. |
| 6 | Constraints and invariants | stdlib-only; Python >= 3.11; `build_parser()` unchanged; two-stage gate. |
| 7 | Interfaces to freeze | Architecture.md section 22: module path, re-export rule, late-import boundary. |
| 8 | Lanes | Developer extracts the family; Tester proves parity; Reviewers verdict. |
| 9 | Unknowns and assumptions | Helpers still defined in engine.py are imported, not duplicated (owner: architect). |
| 10 | Evidence plan | Focused command tests, full suite, CI, CEO gate battery. |

## Brief (M36 - engine split, review family)

The user chose milestone-by-milestone continuation (P-0015). Architecture §22
already freezes `<family>.py` extraction, so this milestone only moves the
`review` command family.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `review` command family lives in `src/teamwork/commands/review.py` with byte-identical CLI behaviour. |
| 2 | User and job | The owner wants engine.py conflicts bounded to one family per PR; good = no CLI change and a smaller engine. |
| 3 | Deliverables | `commands/review.py`, engine re-exports, parity tests. |
| 4 | Acceptance criteria | AC-M36-1 family moved and re-exported; AC-M36-2 CLI/review queue/packet parity; AC-M36-3 import has no cycle or side effect; AC-M36-4 prior criteria, suite and CI green. |
| 5 | Non-goals | No other family moved, no interface or gate change, no new command. |
| 6 | Constraints and invariants | stdlib-only; parser unchanged; two-stage gate; Reviewer-only merge. |
| 7 | Interfaces to freeze | Architecture.md §22 (already frozen): module path, re-export rule, late-import boundary. |
| 8 | Lanes | Developer extracts; Tester certifies parity; Reviewers verdict. |
| 9 | Unknowns and assumptions | `_review_tree_lines` stays in engine.py and is imported (owner: developer). |
| 10 | Evidence plan | Focused review tests, full suite, CI, CEO gate battery. |

## Brief (M37 - engine split, audit family)

Continuing milestone-by-milestone (P-0015). Architecture §22 already freezes
the extraction pattern; this milestone moves the `audit` command family.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `audit` command family lives in `src/teamwork/commands/audit.py` with byte-identical CLI behaviour. |
| 2 | User and job | Bound engine.py merge conflicts to one family per PR. |
| 3 | Deliverables | `commands/audit.py`, engine re-exports, parity tests. |
| 4 | Acceptance criteria | AC-M37-1 moved and re-exported; AC-M37-2 audit output parity; AC-M37-3 no import cycle; AC-M37-4 prior criteria, suite and CI green. |
| 5 | Non-goals | No other family moved, no CLI/gate change. |
| 6 | Constraints and invariants | stdlib-only; parser unchanged; two-stage gate. |
| 7 | Interfaces to freeze | Architecture.md §22 (already frozen). |
| 8 | Lanes | Developer extracts; Tester certifies; Reviewers verdict. |
| 9 | Unknowns and assumptions | Audit helper sections outside the moved block stay in engine.py and are imported. |
| 10 | Evidence plan | Focused audit tests, full suite, CI, CEO gate battery. |

## Brief (M38 - engine split, memory family)

Continuing milestone-by-milestone (P-0015). Architecture §22 already freezes
the extraction pattern; this milestone moves the `memory` command family.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `memory` command family lives in `src/teamwork/commands/memory.py` with byte-identical CLI behaviour. |
| 2 | User and job | Bound engine.py merge conflicts to one family per PR. |
| 3 | Deliverables | `commands/memory.py`, engine re-exports, parity tests. |
| 4 | Acceptance criteria | AC-M38-1 moved and re-exported; AC-M38-2 memory CLI parity; AC-M38-3 no import cycle; AC-M38-4 prior criteria, suite and CI green. |
| 5 | Non-goals | No other family moved, no CLI/gate change. |
| 6 | Constraints and invariants | stdlib-only; parser unchanged; two-stage gate. |
| 7 | Interfaces to freeze | Architecture.md §22 (already frozen). |
| 8 | Lanes | Developer extracts; Tester certifies; Reviewers verdict. |
| 9 | Unknowns and assumptions | Memory helper sections outside the moved block stay in engine.py and are imported. |
| 10 | Evidence plan | Focused memory tests, full suite, CI, CEO gate battery. |

## Brief (M39 - engine split, merge/pr family)

Continuing milestone-by-milestone (P-0015). Architecture §22 already freezes
the extraction pattern; this milestone moves the `pr`/merge command family.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `pr` command family lives in `src/teamwork/commands/merge.py` with byte-identical CLI behaviour. |
| 2 | User and job | Bound engine.py merge conflicts to one family per PR. |
| 3 | Deliverables | `commands/merge.py`, engine re-exports, parity tests. |
| 4 | Acceptance criteria | AC-M39-1 moved and re-exported; AC-M39-2 PR/merge CLI parity; AC-M39-3 no import cycle; AC-M39-4 prior criteria, suite and CI green. |
| 5 | Non-goals | No other family moved, no CLI/gate change, no merge-policy change. |
| 6 | Constraints and invariants | stdlib-only; parser unchanged; Reviewer-only merge unchanged. |
| 7 | Interfaces to freeze | Architecture.md §22 (already frozen). |
| 8 | Lanes | Developer extracts; Tester certifies; Reviewers verdict. |
| 9 | Unknowns and assumptions | Helpers outside the moved block stay in engine.py and are imported. |
| 10 | Evidence plan | Focused PR tests, full suite, CI, CEO gate battery. |

## Brief (M40 - engine split, dispute family)

Continuing milestone-by-milestone (P-0015). Architecture §22 already freezes
the extraction pattern; this milestone moves the `dispute` command family.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `dispute` command family lives in `src/teamwork/commands/dispute.py` with byte-identical CLI behaviour. |
| 2 | User and job | Bound engine.py merge conflicts to one family per PR. |
| 3 | Deliverables | `commands/dispute.py`, engine re-exports, parity tests. |
| 4 | Acceptance criteria | AC-M40-1 moved and re-exported; AC-M40-2 dispute CLI parity; AC-M40-3 no import cycle; AC-M40-4 prior criteria, suite and CI green. |
| 5 | Non-goals | No other family moved, no CLI/gate change, no tribunal-rule change. |
| 6 | Constraints and invariants | stdlib-only; parser unchanged; three-round cap unchanged. |
| 7 | Interfaces to freeze | Architecture.md §22 (already frozen). |
| 8 | Lanes | Developer extracts; Tester certifies; Reviewers verdict. |
| 9 | Unknowns and assumptions | Helpers outside the moved block stay in engine.py and are imported. |
| 10 | Evidence plan | Focused dispute tests, full suite, CI, CEO gate battery. |

## Brief (M44 - engine split, skill family)

Continuing milestone-by-milestone (P-0015). Architecture §22 already freezes
the extraction pattern; this milestone moves the `skill` command family.

### Original prompt (verbatim)

- 2026-11-29 — `@tw finish the rest` → `1` (continue milestone-by-milestone)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | The `skill` command family lives in `src/teamwork/commands/skill.py` with byte-identical CLI behaviour. |
| 2 | User and job | Bound engine.py merge conflicts to one family per PR. |
| 3 | Deliverables | `commands/skill.py`, engine re-exports, parity tests. |
| 4 | Acceptance criteria | AC-M44-1 moved and re-exported; AC-M44-2 skill CLI parity; AC-M44-3 no import cycle; AC-M44-4 prior criteria, suite and CI green. |
| 5 | Non-goals | No other family moved, no CLI/gate change, no skill-library policy change. |
| 6 | Constraints and invariants | stdlib-only; parser unchanged; two-stage gate. |
| 7 | Interfaces to freeze | Architecture.md §22 (already frozen). |
| 8 | Lanes | Developer extracts; Tester certifies; Reviewers verdict. |
| 9 | Unknowns and assumptions | Helpers outside the moved block stay in engine.py and are imported. |
| 10 | Evidence plan | Focused skill tests, full suite, CI, CEO gate battery. |

## Objective

Turn the private `tw` skill into a self-contained, reusable,
cross-platform open-source **skill for coding agents**: one directory cloned into
the host's skill location, with the stdlib-only engine bundled inside it and also
distributable as the optional `teamwork-agents` package (built and released as a
GitHub-release wheel; not yet published to PyPI) and as the `@nidvue/teamwork`
package on npm, a full development → test → build → verify → release pipeline that
ships every tag to GitHub **and** npm and refreshes the published site from the
released revision, polished documentation aimed at adoption, and a public GitHub
repository at `Nidvue/Teamwork` that is safe to open (zero private information). The skill is the product; the package is a convenience face on the
same engine.

"Finished" means: a stranger can clone the skill into the skills directory of any
agent host, or run the repo in place, on Linux, macOS or Windows, name the skill
in a request to bootstrap an autonomous multi-agent team workspace, and every claim in the README is backed by a CI run, a test, or a
released artifact — with no personal data anywhere in the tree or in git history.

## Definition of done

- [ ] AC-1 Installable package: `python -m build` produces an sdist and a wheel;
      the wheel contains the packaged skill bundle; a clean-venv
      `pip install <wheel>` then `teamwork --version` exits 0 - proof:
      `scripts/verify_release.py`
- [ ] AC-2 No-third-party-dependency runtime: from a git checkout,
      `python3 scripts/teamwork.py --help`, `python3 -m teamwork --help` and
      `teamwork --help` all exit 0 with only the standard library - proof:
      `tests/acceptance/test_entrypoints.py`
- [ ] AC-3 Test suite: `pytest tests/` passes with >= 60 collected tests spread
      over unit, integration and acceptance layers; every required layer for
      every area is recorded and passing in `teamwork.py tests plan` - proof:
      `pytest -q` and `teamwork.py tests plan`
- [ ] AC-4 CI matrix: `.github/workflows/ci.yml` runs lint, type-check, a
      five-cell test matrix (ubuntu Python 3.11/3.12/3.13, macOS 3.13,
      Windows 3.13), a build job and a privacy scan; every job is green on the
      pushed revision - proof: `gh run list --json displayTitle,conclusion`
- [ ] AC-5 Privacy: `scripts/privacy_scan.py` exits 0 over the working tree and
      over full git history; no personal email, no API key or provider token, no
      absolute personal path (including mounted homes), no personal domain, no
      agent-host configuration (auth, settings, sessions, model stores) and no
      tracked local state (`.pi/`, virtualenvs, build output, caches, `Scratch/`)
      in any tracked file or commit - proof:
      `python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt`
      **Green as measured on the merged revision** (`PASS - 0 finding(s)` over
      tree and full history). `--history` walks every ref, so an unmerged branch
      that quotes a private path turns it red until that branch is fixed or
      discarded: that is why the gate is read on the merged revision and not on a
      working branch. The earlier red note is kept in the gaps table (G-2, G-8),
      not in this criterion.
- [ ] AC-6 Documentation: README plus a docs site (mkdocs) plus CONTRIBUTING,
      SECURITY, CODE_OF_CONDUCT, CHANGELOG, CITATION; `teamwork.py links`
      reports zero broken links - proof: `teamwork.py links`
- [ ] AC-7 Release: tag `v1.0.0` publishes a GitHub Release with wheel, sdist,
      `SHA256SUMS` and an SPDX+CycloneDX SBOM, all attested - proof:
      `gh release view v1.0.0 --json assets`
- [ ] AC-8 Discoverability: repository description, homepage, topics, license and
      a social-preview asset are set; README opens with a pitch, badges, a demo
      and a comparison table - proof: `gh repo view --json description,repositoryTopics`
- [ ] AC-9 Cross-platform: no POSIX-only call in the runtime path
      (`fcntl`, `termios`, `pwd`, `grp`, `os.fork`, `shell=True`); lock and path
      handling is portable and has an explicit Windows-mode test; the Windows CI
      job is green - proof: `tests/unit/test_portability.py` + CI
- [ ] AC-10 End-to-end acceptance: from the *installed wheel* in a clean temp
      directory, `teamwork init` → `criteria add` → `task add` → `selfcheck` →
      `review` → `loop` runs and `loop` reports STOP - proof:
      `tests/acceptance/test_full_loop.py`
- [ ] AC-11 Team self-audit: `teamwork.py loop` reports STOP for this repository
      and `teamwork.py audit` reports zero problems - proof: `teamwork.py loop`,
      `teamwork.py audit`
- [ ] AC-12 Licensing and provenance: `LICENSE` (AGPL-3.0) is present and
      referenced from README and `pyproject.toml`; CHANGELOG and CITATION
      present; every release artifact carries a checksum - proof:
      `ls LICENSE CHANGELOG.md CITATION.cff`
- [ ] AC-13 Image generation owned by the Designer: `roles/designer.md` carries
      the vector-first medium choice, the offline `imaging probe` with a ranked
      model table and a fallback ladder, the generate-review-**improve** loop with
      a 3-round cap and the privacy/licence red lines; `docs/Team/Design.md`
      records each asset with a review log and an improvement log; there is no
      separate `Imaging.md` - proof: `tests/unit/test_imaging.py`
- [ ] AC-14 The updated skill is installed and runnable: `teamwork imaging probe`
      exits 0 from the repo and from an installed skill directory, and `init`
      creates `Design.md` (and no `Imaging.md`) whose template carries the
      visual-asset sections - proof:
      `python3 <skill-dir>/scripts/teamwork.py imaging probe`
- [ ] AC-15 Staged, review-gated push: `roles/release-engineer.md` and
      `references/Engineering.md` require the Release Engineer to push per
      reviewed + merged milestone only after the Reviewer passes with no open
      finding, with the build/tests/privacy/link gates green on that revision and
      CI green on the pushed SHA, routing a red run to the owning role - proof:
      `tests/unit/test_skill_contracts.py`
- [ ] AC-16 Local **and** CI certification by the Tester: `roles/tester.md` and
      `references/Testing.md` require both signals on the pushed revision,
      treat divergence as a defect, route failures to the owning agent, and forbid
      reporting a suite green while the matching CI run is red - proof:
      `tests/unit/test_skill_contracts.py`
- [ ] AC-17 CI triggers are path-filtered: a documentation or image-only change
      never runs the code matrix, while every shipping path (src, scripts, tests,
      roles, references, templates, packaging, workflows) always does; the
      ignored prose/media paths run a cheap docs check (links, privacy,
      `mkdocs --strict`) so a documentation leak is still caught - proof:
      `tests/unit/test_skill_contracts.py`, `docs/Team/Release.md`

- [ ] AC-18 Skill-first presentation and public namespace: every adoption surface
      (README, `docs/index.md`, `docs/guide/install.md`, `docs/guide/quickstart.md`,
      `docs/guide/architecture.md`, `assets/demo.svg`, mkdocs nav) installs Teamwork
      by cloning the skill into the host (plain files, nested `.git` dropped) and
      invokes it by naming the skill - `use the tw skill: <prompt>`, or
      `/tw <prompt>` where the host maps skills to commands; the Python
      package appears only as an optional engine; repository URLs use
      `Nidvue/Teamwork` in every tracked file except the historical audit records -
      proof: `tests/unit/test_skill_contracts.py`, `python3 scripts/teamwork.py links`
- [ ] AC-19 Tree hygiene: no unreferenced, duplicate or superseded file is left in
      the tree; every census hit is either deleted in a recorded task or justified
      in the Archive, and the hygiene guards stay green - proof:
      `python3 -m pytest -q tests/unit/test_hygiene.py` plus `teamwork.py audit`
- [ ] AC-20 Docs truth: every state claim in `docs/Team/` and the README (red /
      green / done / version / tag) matches a command re-run on the merged
      revision, and no contradiction is left inside one document - proof:
      `python3 scripts/check_release_consistency.py` plus `teamwork.py links`
- [ ] AC-21 Test-suite portability: the suite is green on a Windows host with
      Developer Mode off and no GNU make, because each such test works there or
      skips with a stated reason, and a regression test pins each guard - proof:
      `python3 -m pytest -q`
- [ ] AC-22 npm parity: every `v*` tag publishes `@nidvue/teamwork` at exactly the
      tag's version to the npm registry from that tagged revision
      (`npm publish --access public --provenance`), a re-run of the same tag is
      idempotent, and the online release gate reports R3 ok against the published
      tarball digest - proof: the release run's npm job for the tag plus
      `scripts/check_release_consistency.py --online`
- [ ] AC-23 Pages on release: a `v*` tag rebuilds and deploys the GitHub Pages
      site from the released revision, the site builds `--strict`, and it names npm
      as an install channel without a stale or pinned version claim - proof: the
      release run's pages job for the tag, `mkdocs build --strict`,
      `teamwork.py links`

## M10 - Cross-session bus, claims and the push adapter (this engagement)

Two lanes in two worktrees of one project could not see each other: the mailbox is per
team and per checkout, so an announcement reached one lane and a shared file had no
owner. M10 adds the project-rooted bus, the live claim register and the extension that
wakes a session on arrival.

| AC | requirement | task | artifact | evidence |
|---|---|---|---|---|
| AC-BUS-1 | `bus_root` is `$TEAMWORK_BUS`, else `<project>/.pi/Teamwork/Bus`; one message is one file under its address key | T-0133 | `docs/Team/Architecture.md` 17.1 | commit 17cc7aba |
| AC-BUS-2 | `team:` is a read-only bus announcement closed by the sender or TTL and `session:` is take-able with a second taker refused; `*` and `role:` resolve to roster instances at send time and land in the mailbox | T-0133 | `docs/Team/Architecture.md` 18.2 | commit 96ce8ea6 |
| AC-BUS-3 | `message inbox --for <instance>` is team rows then bus rows in one `(priority rank, created)` sort | T-0133 | `references/State.md` (The bus and the claim register) | commit 96ce8ea6 |
| AC-CLM-1 | `claim add` refuses a live, unexpired claim on the same path, task or area and names the holder; TTL defaults to 120 minutes | T-0134 | `docs/Team/Architecture.md` 17.3 | UNVERIFIED - the frozen target of D-20261117-CEO part 4, not implemented on `main`: `src/teamwork/claims.py` is absent and `teamwork.py claim list` exits 2 with an argparse error; the unmerged deliverable is commit ca6bde25 |
| AC-BUS-4 | `teamwork-bus.ts` registers the session key, delivers pending mail at `before_agent_start`, refuses a `write` to a claimed path, and is shipped and registered by the installer | T-0135 | `docs/Team/Architecture.md` 17.4 | commit 76d970d0 |
| AC-BUS-5 | the bus directory a reader opens is the encoded key, and `busKey` in `extensions/teamwork-bus.ts` names a directory exactly as `messages.bus_key` does in the engine | T-0010 | `tests/unit/test_lane_display.py` (`test_the_shipped_bus_extension_drives_its_handlers`) | commit 9c3acd36 |
| AC-BUS-6 | no bus path component carries a character a Windows filesystem refuses (`*`, `:`, `?`, `"`, `<`, `>`, `|`) | T-0010 | `tests/unit/test_messages_bus.py` (`test_only_the_team_and_session_scopes_reach_the_bus`) and the parity check `no bus key carries an illegal path character` in `tests/unit/test_lane_display.py` | commit 9c3acd36 |
| AC-DOC-1 | the three surfaces are documented once each, in the record that owns them, with the known limitation named | T-0011 | this section, section 17, `references/State.md`, `SKILL.md` | this commit |

Non-goals: no daemon, no socket, no cross-machine transport, no change to the team tree.

## M11 - Solid review pass (closed)

Objective restated from the user brief: review code, logic, workflow, documents
and files systematically; make each of them solid for its purpose; remove
unnecessary files; update stale ones. Non-goals: new engine features, a roster
redesign, PyPI publication.

Exit condition: AC-3, AC-5, AC-6, AC-11, AC-19, AC-20, AC-21 verified by a role
other than the author on the merged revision.

Baseline measured before any lane started (`14fb51e5cf422f02e2e807da6902569b4f69f7e3`, win32, py3.13, `.venv`):
`pytest -q` -> 11 failed / 1217 passed / 28 skipped; `ruff check` and
`ruff format --check` clean; `links` 0 issues; `privacy_scan --tree --history`
PASS; `check_release_consistency` 0 problems; `audit` 0 problems on a fresh team
tree. The failures reproduce a single class: tests that need a privilege or tool
the host does not have, plus one real engine defect (`resources.self_invocation()`
returns a command `shlex.split` mangles on Windows).

## M12 - Release parity: GitHub, npm, Pages (this engagement)

Objective, from the operator's directive: a release goes to **both** GitHub and
[npm](https://www.npmjs.com/package/@nidvue/teamwork) (accessed 2026-10-28), and
the GitHub Pages site is updated accordingly, so all three faces describe one
tagged revision.

Non-goals: a PyPI publication, a new engine feature, a roster change, and
re-tagging or moving any published tag.

Exit condition: AC-22 and AC-23 verified by a role other than the author on the
merged revision, and the two open release defects (release-engineer T-0011,
T-0012) closed.

Baseline measured before any lane started (`334e96cb4c473ec9f2ee3201c72cf682cc48f326`, the `v1.3.0` head):
`npm view @nidvue/teamwork dist-tags` -> `latest: 1.1.2` while
`git tag -l --sort=-v:refname | head -1` -> `v1.3.0`; `.github/workflows/release.yml`
has no npm job (`grep -c 'npm publish' -> 0`); `.github/workflows/docs.yml`
triggers on `main` pushes and pull requests only, so a tag deploys nothing; the
`github-pages` environment allowed the `main` branch only - the CEO added `v*`
during intake (D-20261028-CEO-3), so that sentence describes the state the lanes
started from, not the state today. The `v1.3.0` publish job failed on its first
attempt with `Not Found - releases/assets#update-a-release-asset` and succeeded on
attempt 2 of the same run (`gh run list --workflow Release --json attempt,headBranch
-L 1` -> `"attempt": 2` for `v1.3.0`), because two assets were named `SHA256SUMS`;
and the pushed `main` was briefly red on the release-consistency gate because the
tag was pushed after the branch.

## M13 - Code integrity, CI truth and reviewer throughput (this engagement)

Objective, from the operator's directive: a systematic review of the code that
fixes what it finds, the CI errors fixed, and the reviewer lane made faster
because it had become the team's bottleneck.

Non-goals: new product features, a roster re-tier, changing a published tag, or
any history rewrite.

Exit condition: AC-R1..AC-R9 verified by a role other than the author on the
merged revision, `teamwork.py coordination --strict` exits 0, and CI is green on
the pushed revision.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-R1 | the full local gate and CI are green on the merged revision | Developer | Tester |
| AC-R2 | `check_release_consistency.py --offline` is 0 on main after `v1.4.2` and on a branch cut from it | Developer | Reviewer |
| AC-R3 | the committer guard audits the PR change-set, and an unreadable range reads the tip commit only | Developer | Reviewer |
| AC-R4 | `review --queue` lists submitted work, the claim lease follows the profile, `review --next` claims + packets atomically, each tested | Developer | Reviewer |
| AC-R5 | `coordination --strict` has no high finding; an abandoned PR is one still open | Developer | Reviewer |
| AC-R6 | `docs/Team/Board.md` is equal to the queues and `test_board_matches_tool.py` passes | CEO | Reviewer |
| AC-R7 | every change here was independently reviewed and archived | Reviewer | CEO |
| AC-R8 | the feature-team rules are enforced end to end: a ready feature holds its sliced task, a foreign squad cannot claim it, an overlapping path is refused | Tester | Reviewer |
| AC-R9 | `docs/Team/Board.md` renders the open features once with their owner and squad, and `board --check` fails on drift | CEO | Reviewer |

The measured baseline and the audit lanes are in [Plan](Plan.md) M13. Findings
that this engagement does not fix carry a task with the audit row as evidence;
none is dropped silently.

## M14 - Tree truth (this engagement)

Objective, from the operator's directive: continue the project and finish the
job. The claims that the tree is true, the assets are sound and the code is clean
had been carried by prose, so they are re-measured as machine criteria and
repaired where the measurement disagreed.

Non-goals: a new engine feature, a roster change, a published tag, an npm
publication, any history rewrite.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-1 | every public document states only facts the tree supports; no stale version, path, count, command or date claim | Technical Writer | Reviewer |
| AC-2 | every visual asset is referenced, valid, accessible, on-pitch and free of an external font or network dependency | Designer | Reviewer |
| AC-3 | no unnecessary file, comment or scratch artefact remains; `ruff check`, `ruff format --check` and `pytest` are green | Developer | Tester |
| AC-4 | an independent Reviewer lane re-reads the diff, runs its own checks and passes the revision before merge | Reviewer | CEO |

Exit condition: the four criteria verified by a role other than their owner on
the merged revision. The measured baseline, the three defect classes it produced
and the review record are in [Plan](Plan.md) M14.

## M15 - Authority and attention (this engagement)

Objective, from the operator's directive: study
[dsh-superagent](https://github.com/deepseek-ai/dsh-superagent-prototype) and
adopt what it proves, into the skill itself. The adopted half is the one this
team lacks: **who may start work, and what needs a person** - a Mandate with a
strength, an accept mode for proactive work, idempotent intake, an attention
queue and a stage table computed from records. The comparison and the rejected
half are in [Research](Research.md) section 10.

Non-goals: a new roster role, any change to the workspace format that an older
tree cannot read, a pushed release, a history rewrite, and any redesign of the
review gate (the two-stage gate and the ledger stay exactly as they are).

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-8 | `task add` is idempotent on `--key` and records a mandate (`explicit`/`inferred`) with its basis; a repeated add returns the existing id and creates nothing | Developer | Reviewer |
| AC-9 | proactive assignment is gated by `PulseMode` (`off`/`observe`/`auto`); `observe` records the dispatch it would have made and claims nothing, and an `inferred` task is never claimed outside `auto` | Developer | Reviewer |
| AC-10 | `attention` records what needs a person (`add`/`list`/`resolve`), `loop` counts open items and blocks STOP on an open authorization, and a healthy team prints none | Developer | Reviewer |
| AC-11 | `stage` classifies every in-flight task into a person-stage or a working-stage from records alone, by a first-match table, and names the row it matched | Developer | Reviewer |
| AC-12 | the adoption is documented with a direct URL and access date per source, and every claim it makes is reproducible against the tree | Technical Writer | Reviewer |

Exit condition: AC-8..AC-12 verified by a role other than their owner on the
merged revision, `tests plan` with no gap in the touched areas, and the
M14 and M15 criteria all closed in the same STOP.

## M17 - Institutional memory: lessons and prefixed skills (this engagement)

Objective, from the operator's directive: every agent remembers the useful
knowledge and the mistakes it has made and works to stop the mistakes recurring;
an agent can turn such a mistake into a local skill that fixes the workflow; the
agents accumulate project knowledge and experience over time so they become
fluent with the project and make better decisions; an agent can also create a
skill for any regularly performed task by itself; and every skill the team
creates carries one fixed prefix so a reader recognises it on sight.

The mechanism is four records and one view. A **lesson** names a mistake the
agent actually made, its cause, the rule now followed and the evidence - stored
in the role's shared memory so every instance sees it at startup. A **skill** with
`kind: mistake` cites that lesson (`prevents: L-nnnn`) and is created only from
it; a skill with `kind: workflow` captures a repeated flow that is not a defect.
A **knowledge entry** records one durable fact, experience, preference, gotcha or
rule about this project with its evidence, tags and use count, so the team's
understanding accumulates across sessions instead of evaporating. A **context
tree** then addresses memory, lessons, knowledge, skills, docs and tasks as one
`ctx://` view with three levels of detail and scoped retrieval, so an agent can
find what the team already knows instead of re-asking; the design is adopted from
[OpenViking](https://github.com/volcengine/OpenViking) (accessed 2026-11-03) and
frozen in section 16. Both skill kinds are named `tw-*`, enforced at creation and
linted on the tree. The full contract is [Architecture](Architecture.md) sections
14, 15 and 16.

Non-goals: a new roster role, a hosted memory service, changing the two-stage
gate, retrofitting lessons into the archived history, or rewriting an archived
record. Existing records keep their historical names; live references move.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-M17-1 | every team-created skill is named with the fixed prefix `tw-`; `skill create` refuses any other name, `harness lint` reports rule `PREFIX` for an unprefixed skill directory, and the two legacy skills are renamed with every live reference resolving | Developer | Reviewer |
| AC-M17-2 | every agent records each mistake as a lesson (`lesson add`) with failure, cause, rule and evidence, and `teamwork load` surfaces that role's open lessons at startup | Developer | Reviewer |
| AC-M17-3 | a lesson is closed with a recorded fix and, when the flow changes, a `tw-` skill created with `--from-lesson` that carries `kind: mistake` and `prevents: L-nnnn` in the file and the registry, with `lesson list` showing the link | Developer | Reviewer |
| AC-M17-4 | agents create reusable `tw-` skills for repeated flows (`kind: workflow`); `skill candidates` surfaces repeated areas and review-failure mistake candidates; the shared-skill rules (branch, PR, review, merge) still apply | Developer | Reviewer |
| AC-M17-5 | the prefix, the lesson loop and the two kinds are stated in the always-on surfaces (`SKILL.md`, `templates/AGENTS.md` and the root `AGENTS.md` block, `references/`, the CLI guide, `CHANGELOG.md`) and every published command executes | Technical Writer | Reviewer |
| AC-M17-6 | every agent accumulates project knowledge as evidence-backed `K-` records in `Knowledge.md`; `load` surfaces the top-ranked entries at startup, `knowledge search` finds them, a duplicate is one entry, and a superseded entry is marked rather than silently contradicting the new one | Developer | Reviewer |
| AC-M17-7 | one `ctx://` view addresses memory, lessons, knowledge, skills, docs and tasks at L0/L1/L2 with a directory-scoped deterministic `find` and a read-only `digest`; it adds no store, every node resolves to its existing source, and knowledge carries `kind` (`fact`/`experience`/`preference`/`gotcha`/`rule`) | Developer | Reviewer |

Ids are namespaced (`AC-M17-n`) because the numeric `AC-<n>` space is bound to the
pre-M17 definition-of-done table by `tests/unit/test_traceability_matrix.py`; a
new milestone names its own ids instead of silently entering that matrix.

Exit condition: AC-M17-1..AC-M17-7 verified by a role other than their owner on
the merged revision, the lane tasks archived with a Reviewer pass, and the M17
test layers recorded and passing.

## M18 - Throughput and token economy (this engagement)

Objective, from the operator's directive: optimize the roles, organization,
structure, hierarchy, order and tasks so the whole team has no bottleneck, and
optimize token consumption against the team's own history and track records. The
measured baseline and every change are in [Throughput](Throughput.md); this
section holds the criteria.

The baseline says the bottleneck is **review rework**, not review capacity: 41%
of verdicts fail and 47.7% of targets need a second verdict, while nine reviewer
lanes at intake (four now) wait on two items. The second finding is roster
over-supply: 34 instance directories for ten open tasks. The third is on-demand
reads: one whole `Archive.md` read is ~635k tokens, five times the entire
always-on prompt.

Non-goals: a new org layer, a second store, a hosted dashboard, deleting history,
or moving a cap to make a check pass.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-M18-1 | a measured baseline (review latency, rework share, queue depth, instance count, always-on bytes, on-demand document sizes) ranks the bottlenecks and every optimization is tied to a number a command re-reads | CEO | Reviewer |
| AC-M18-2 | the roster is right-sized: idle instances retired, slim default, scale-on-demand; `harness budget` reports the bytes a startup actually loads separately from recall-only stores, so no lane is silently over the cap | CEO | Reviewer |
| AC-M18-3 | token-aware navigation and review gates exist: `archive --task`, `coordination` reviewer-oversupply, `preflight` slice warning, and the read-by-id / right-sized-slice / review-first-pass rules are in the always-on surfaces | Developer | Reviewer |

Exit condition: AC-M18-1..AC-M18-3 verified by a role other than their owner on
the merged revision, the lane tasks archived, and the report's baseline
re-readable by its commands.

**Stage state at this cut:** AC-M18-1 and AC-M18-3 verified; AC-M18-2 **open** -
the roster cut lost 102 artifact paths (`L-0001`) and the M17 docs pushed
Developer/Reviewer startup over the cap. The context proof (T-0005) is still in
progress. Do not read this milestone as closed.

## M20 - Agent memory: accumulate experience, spend less context (this engagement)

Intake: the operator asked for a deep research pass on agent-memory design and then
a refactor of this team's own memory system so agents accumulate knowledge and
experience, decide and act better over time, without exploding the token cost of
retrieval or the time cost of "thinking about what they know".

Research, design, budgets and falsifiers: [MEMORY](Memory.md). Non-goals: a vector
database, an embedding or network service, a second store, a background daemon, an
LLM in the retrieval path, or raising the always-on cap.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-M20-1 | `memory pack` injects task-relevant lessons/knowledge within a byte budget, deterministically, and is smaller than the `load` it replaces | Developer | Reviewer |
| AC-M20-2 | one `memory search` reaches lessons, knowledge and memory, ranked by the same score, and caps its output | Developer | Reviewer |
| AC-M20-3 | `memory dream --apply` merges duplicates, archives stale records and reports contradictions without deleting or rewriting a record, is idempotent, and records one auditable ledger event per action | Developer | Reviewer |
| AC-M20-4 | no store grows unbounded: every record keeps provenance and the dream report proves the byte delta | Developer | Reviewer |
| AC-M20-5 | the always-on cap is unchanged, `loop`/`audit` stay green on the merged revision, and the measured before/after is recorded in [MEMORY](Memory.md) 5 | CEO | Reviewer |

Exit: AC-M20-1..AC-M20-5 verified by a role other than their owner on the merged
revision, the layers recorded in `Tests.md`, and the measured delta written into
[MEMORY](Memory.md).

## M21 - Parallel, asynchronous lanes: the team runs itself (this engagement)

Intake: the operator asked that the team's agents work in true parallel and
asynchronously on their own, without an extra host plugin, and that they use the
memory system the way the Anthropic agent-memory components describe.

Design and measured waves: [Memory](Memory.md) 4.5, [Architecture](Architecture.md)
(src/teamwork/lanes.py), [Plan](Plan.md) M21. Non-goals: a hosted service, a
scheduler daemon, a second state store, a host plugin, or a lane that writes
outside its own worktree.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-M21-1 | `teamwork swarm run` starts detached agent lanes from the board's own records, recomputes every wave from those records, and `lane list`/`lane status` reconcile each lane with its process and outcome - with no host plugin and no new runtime dependency | Developer | Reviewer |
| AC-M21-2 | a lane takes its work from the board (`task next` or a review claim) and owns one packet, one record and one log per run; two lanes never share a checkout, because the packet starts the branch with `--worktree` | Developer | Reviewer |
| AC-M21-3 | a lane that dies, times out or leaves no board change is reconciled: the outcome is recorded, the attempt is bounded (`LaneAttempts`), and the claim is left to the CEO instead of silently retried forever | Developer | Reviewer |
| AC-M21-4 | every spawned lane's prompt carries the task-aware memory pack, bounded by the same 4,000-byte budget `memory pack` uses, so a parallel wave does not pay for the whole store per lane | Developer | Reviewer |
| AC-M21-5 | a real wave on this host is recorded with its lanes, pids, outcomes and the board changes it produced, and the summary is re-derivable with `lane list --all` | CEO | Reviewer |
| AC-M21-6 | a lane's own work can land unattended: the commands its packet teaches parse, and a Reviewer's pass merges with no ambient environment override while the R1 hook still refuses a lane committing on the default branch | Developer | Reviewer |
| AC-M21-7 | silence is judged only where a per-process CPU signal is observable: on a host with no `/proc` a lane is never called silent, the record names why, and only the deadline ends it | Developer | Reviewer |

Exit: AC-M21-1..AC-M21-5 verified by a role other than their owner on the merged
revision, the wave evidence recorded in [Plan](Plan.md) M21, and the measured
packet bytes in [Memory](Memory.md) 5.

## M22 - Memory that corrects itself, finds its transcripts and shows its index (this engagement)

Intake: the operator asked that the team's memory system follow the components the
Anthropic agent-memory research names. The previous milestone built the write side
(notes, pack, search, dream). This one builds the three components that were still
missing and records why the fourth is deferred: **correction against ground truth**,
**transcript reach**, and a **small injected index**. Contract, measurements and
falsifiers: [MEMORY](Memory.md) 8-12. Research record: [RESEARCH](Research.md).

Non-goals: a wiki page store, embeddings or a vector index, a network service, a
second store, a background daemon, an LLM in the retrieval path, an edit to a
record's statement or evidence by any pass, and raising the always-on cap.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-M22-1 | `memory verify` re-resolves every record's evidence against ground truth (a git revision, a `path:line`, a URL with an access date) and reports `verified`/`drifted`/`unverifiable` per record deterministically with no model call; `memory dream` reports the drifted set | Developer | Reviewer |
| AC-M22-2 | `memory dream --focus <goal\|T-id>` narrows which records are verified and in what order, while a plain run is byte-identical to the unfocused one | Developer | Reviewer |
| AC-M22-3 | `context find` and `recall` reach the transcripts (`Ledger.jsonl` and `Agents/*/WorkLog.md`) under the same capped, pointer-citing contract as the other stores, so a session log is retrievable and not only written | Developer | Reviewer |
| AC-M22-4 | `load` and every lane packet open with a memory index header (topic -> pointer) capped at 800 B and 8 lines and charged against the pack budget (index + pack <= 4000); net <= 0 on the whole output where a role has verbose content to displace, and at most 800 B where it has no open lessons, pinned by a zero-lesson fixture test - revised by the `D-0009` ruling ([MEMORY](Memory.md) 11) | Developer | Reviewer |
| AC-M22-5 | [MEMORY](Memory.md) and [STATE](../../references/State.md) describe the merged behaviour with a measured before/after, no pass deletes or rewrites a record, and `loop`/`audit` green is asserted at the M22 close rather than at a mid-milestone deliverable whose revision still carries other lanes' open branches and findings (D-20261109-CEO-5) | CEO | Reviewer |

Exit: AC-M22-1..AC-M22-5 verified by a role other than their owner on the merged
revision, the layers recorded in `Tests.md`, and the measured delta written into
[MEMORY](Memory.md) 13.

## M24 - Live agent status in the pi UI (this engagement)

Intake: the operator asked that the team's current agents - busy or idle - be
visible in the pi UI in real time, each with compact information about what it is
doing and how far along it is, laid out so a glance answers "who is working on
what, and is it moving". Contract: [PI-PACKAGING](Pi-Packaging.md) section 4.

Second round (2026-11-15): the operator asked for the same thing **without
duplicated or redundant information**. Measured at `7390d2f1`: two renderers
exist - `extensions/tw-status.ts` (agents and lanes) and a second,
lanes-only one under `templates/` (the file this milestone deletes) - and
`scripts/build_pi_package.py` copies both into
`dist/@nidvue/teamwork/extensions/`, which `pi.extensions: ["./extensions"]`
loads as two widgets and two footer statuses. `lanedisplay.py` installs only the
lanes-only one, so the host this team runs on shows no agent at all. Inside the
status renderer a live lane is drawn twice: as a `⚙` lane line and again as the
busy instance row that already carries `lane` and `lane_state`.

The label `M23` is the memory milestone ([MEMORY](Memory.md) 15, tasks
`T-0097`/`T-0098`/`T-0011`/`T-0109`); this milestone is renumbered `M24` here and
its criteria are `AC-M24-*`, as that document asked the CEO to do.

Non-goals: a second TUI renderer, a daemon or network service, a persistent log
viewer, any third-party npm package, a new field on the `status` feed, and any
change to the protocol, the gates or the ledger. The widget is a read-only view of
records the engine already writes.

| criterion | state it asserts | owner | verifier |
|---|---|---|---|
| AC-M24-1 | `teamwork.py status` prints, for every instance, its role, `busy`/`idle`, the task id and title it holds when busy, elapsed seconds and a progress signal; `status --json` emits the same as one object with a schema version, each row carrying its live lane's id and state in `lane`/`lane_state`, so no live lane exists only in the `lanes` array | Developer | Reviewer |
| AC-M24-2 | exactly one teamwork renderer exists in the tree, in the built package and on the host: `extensions/tw-status.ts` is shipped under `pi.extensions`, installed by `teamwork.py refresh` and registered once in `settings.json`, and a test fails when a second teamwork renderer file appears in any of those three places | Developer | Reviewer |
| AC-M24-3 | the widget shows a live lane exactly once: an instance holding a live lane renders as one row carrying its lane id and lane state, no separate lane block repeats that instance and task, and `tests/unit/test_pi_status_render.py` asserts the row count and that the lane id appears once | Developer | Reviewer |
| AC-M24-4 | the footer status line carries only what the widget body does not (the busy/total count) and never repeats the header counts, asserted by the renderer test on a payload with busy, idle and live-lane rows | Developer | Reviewer |
| AC-M24-5 | [PI-PACKAGING](Pi-Packaging.md) section 4 describes the single renderer with its measured output, no document or script names the removed renderer, and `teamwork.py links` reports 0 issues on the merged revision | Developer | Reviewer |

Exit: AC-M24-1..AC-M24-5 verified by a role other than their owner on the merged
revision, the integration layer recorded for `area=ui`, and the measured widget
output written into [PI-PACKAGING](Pi-Packaging.md) 4.

## M25 - A decision layer that answers in numbers (this engagement)

Owner: Product Manager. The engine already decides mechanically - `pulse` and
`swarm` assign work, gates fail on digests and exit codes - so this layer covers
only the three judgments a lane would otherwise make in prose, where the number
belongs in the record. The classifier runs in the pi harness, never in the engine:
`Runtime third-party deps | 0` still holds, and no task state may leave the machine
with a secret in it.

| AC | Criterion | Task | Artifact | Evidence |
|---|---|---|---|---|
| AC-DEC-1 | `.agents/skills/tw-decision-first/SKILL.md` exists, names the three judgments with their question type and numeric threshold, and refuses every other question | T-0013 | `.agents/skills/tw-decision-first/SKILL.md` | this commit |
| AC-DEC-2 | a decision made through the layer is recorded as `choice|bool|score p=... confidence=... threshold=... model=... @<rev>`, quoted and never paraphrased | T-0013 | `docs/Team/Decisions.md` D-20261122-CEO, `Knowledge.md` K-0004 | this commit |
| AC-DEC-3 | the layer never closes a task, never replaces a gate or a red line, and state sent to it carries no secret, credential or personal data | T-0013 | the skill's Pitfalls table; `SKILL.md` red lines | this commit |

Exit: AC-DEC-1..AC-DEC-3 verified by a role other than their owner on the merged
revision, the `skill` area records re-run at that revision, and D-20261122-CEO
kept with its falsifier so a future agent can retire the layer on measurement.

## Scope

- In: packaging (`pyproject.toml`, `src/teamwork/`), a thin `scripts/teamwork.py`
  compatibility shim, the bundled skill bundle (`SKILL.md`, `roles/`,
  `references/`, `templates/`), tests (unit/integration/acceptance), CI/release
  workflows for GitHub, npm and Pages, the docs site, community files, privacy
  scanner, release artefacts, GitHub repository metadata, and the published
  `v1.0.0` release.
- Out (not doing): rewriting the engine's behaviour; new team features; a hosted
  service; a web UI; PyPI publication (prepared via trusted publishing but not
  enabled without the owner's token); paid promotion; bot-driven star farming
  (stars cannot be bought or guaranteed - see Risks).
- Constraints (time / budget / technical): Python >= 3.11, standard library only
  at runtime; no secrets in the repo, so npm publishes through Trusted Publishing
  (OIDC) with an `NPM_TOKEN` secret only as a fallback; must install by cloning one
  directory into the agent host's skill location (`SKILL.md` at the repository
  root), with the pip package and the npm package kept as optional faces over the
  same code.
- Invariants that must not break: the existing CLI surface and on-disk team
  workspace format (`.pi/Teamwork/Teams/<Team>/`) stay backward compatible;
  the ledger hash chain stays intact; no user-visible command is removed.

## Metrics

| Metric | Target | How measured |
|---|---|---|
| Test count | >= 60 | `pytest --collect-only -q` |
| CI matrix jobs green | 100% | `gh run list` |
| Runtime third-party deps | 0 | wheel `METADATA` |
| Privacy findings | 0 | `scripts/privacy_scan.py --history` |
| Broken doc links | 0 | `teamwork.py links` |
| Bootstrap time (empty dir) | < 5 s | acceptance test timing |
| Wheel install-to-first-command | < 60 s | `scripts/verify_release.py` |
| Repository hygiene files | 12+ | repo listing |

## Assumptions and open questions

| # | Item | Owner | Status | Resolution |
|---|---|---|---|---|
| 1 | Owner authorises force-push over the single `Initial commit` to erase the personal email in git history | CEO | resolved | User asked to publish without leaking private data; history is one commit containing only `LICENSE` |
| 2 | The previous identity domain is treated as private and is replaced by the configurable default `agents.nidvue.com` (`TEAMWORK_IDENTITY_DOMAIN`) | SecurityAuditor | resolved | The domain must not appear in the published tree or history |
| 3 | Package name on PyPI is `teamwork-agents` (the name `teamwork` is taken); import name is `teamwork` | ReleaseEngineer | resolved | Checked against the PyPI JSON API during research |
| 4 | PyPI publishing is prepared but not executed without an owner token | ReleaseEngineer | resolved | No token available; GitHub Release is the distribution channel |
| 5 | Stars cannot be guaranteed; the project optimises the *conversion* inputs (README, topics, demo, license, releases) | ProductManager | resolved | Documented in Risks.md |
| 6 | GitHub Actions is available for this repository | ReleaseEngineer | open | Verified on the first push |

## Sources

- [The /tw skill](https://github.com/Nidvue/Teamwork/blob/main/SKILL.md) - accessed 2026-10-17
- [GitHub Actions matrix builds](https://docs.github.com/en/actions/using-jobs/using-a-matrix-for-your-jobs) - accessed 2026-10-17
- [PyPA: packaging a Python project](https://packaging.python.org/en/latest/tutorials/packaging-projects/) - accessed 2026-10-17
- [TypeSafe Models: Jev pricing and context limits](https://docs.typesafe.ai/models) - accessed 2026-11-22
- [pi: Use classifier models](https://github.com/earendil-works/pi/blob/main/docs/models.md#use-classifier-models) - accessed 2026-11-22

## Traceability - AC to task to test

Owner: Product Manager. This section is a *method*, not a snapshot: it states which
AC each row closes, which task archived it, which test record proves it, and the
command that re-reads its state. It quotes no revision and no census count - the
commit that writes such a number changes it. Re-read a row with its proof command.

### How the three layers are wired today

| layer | where it lives | who writes it | how an AC is named |
|---|---|---|---|
| acceptance criterion | this file, `## Definition of done` | CEO | `AC-<n>` bullet |
| delivering task | `docs/Team/Archive.md` section per closed task; open work in `Roles/<Role>/TaskQueue.md` | the owning role | free text in `self-check` / evidence |
| test record | `.pi/Teamwork/Teams/Teamwork/Tests.md` via `teamwork.py tests add/run` | the role that ran it | keyed by layer/area, cited here as `<record id> (<layer>/<area>)` |

An AC carries no test-record id of its own, so the link is **documentary**: a row
names a record whose evidence line reproduces the row's proof command. That is why
every cell below carries the layer/area it claims - the guard
`tests/unit/test_traceability_matrix.py` re-resolves every cited record against
`Tests.md` and fails when a record is missing, not `passing`, or filed under a
different layer/area than the row claims.

That re-resolution is **skipped in this tree, and it says so**: this engagement
re-initialized the team state, so `Tests.md` holds none of the ids the record
column cites, and a tree that recognizes none of them can neither certify nor
contradict the column (gap G-10). The ids are therefore historical - the record
that proved the row when it was archived, not a claim that a record resolves
today. Every other guard below runs without the tree.

### State rule

`state` is the conclusion of a run of that row's `proof command`, and it is only
credible because the column is checked against a second statement of the same
fact - the gaps table:

- `green` - every clause of the proof command exits 0, and no gap row blames this
  AC as failing;
- `red (G-n)` - at least one clause exits non-zero, and at least one named gap row
  names this AC together with a failure word.

Two guards hold the column, and they fail differently on purpose:

- `test_a_green_row_is_not_blamed_by_a_gap_and_a_red_row_is` reads the gaps table
  and refuses a contradiction between the two columns - cheap, and it catches an
  inconsistent edit;
- `test_every_deterministic_state_matches_a_real_run` **executes** the proof
  command of every row whose result is a pure function of the tree, and fails when
  the exit code disagrees with the claimed state.

The second one is the load-bearing guard, and it exists because editing prose can
satisfy any check that is inferable from prose: six review rounds proved that. Each
round the guard was widened around one observed hole, and each time the hole moved
one indirection out - first `state` was checked only for spelling, then the gap
cross-check could be defeated by editing both columns together, then the row to
re-run was read from a hand-kept list, so deleting an entry disabled the check for
that row. The version here therefore takes its commands from **this table's own
proof column** and nothing else: there is no list of protected rows to shorten, and
a mutant that edits a row has to make the row's real command agree with it.

Its bound is stated, not hidden. A row is re-run unless it appears in `EXEMPT` in
the guard, and every exemption names one of four reasons: the proof is this pytest
run (so a red suite already fails here), the proof reads the forge and a CI job
without credentials cannot re-read it (`AC-4`, `AC-7`, `AC-8`), a clause reads
the gitignored team tree, which drifts between runs, or - and this one was earned
in review round 9 - the proof asks the live board a question whose answer is only
true on a merged revision (`AC-11` runs `loop` and `audit`; while this
deliverable itself is under review, that board necessarily still lists it, so the
command exits 1 mid-review and 0 after the merge). `AC-3` is exempt as the first
reason: its proof cell opens with the `pytest -q` run and only its second clause
reads the team tree, so the drift reason is declared for that shape but no row
currently needs it. An exemption is not
a bare dict entry: it is a claim about what its row reads, and **this table has to
carry the evidence for it**. The guard holds one evidence pattern per reason -
`pytest` in the cell for `self`, `gh` / `verify_release.py` / a CI workflow for
`forge`, `tests plan` / `TEAMWORK_ROOT` / the team tree for `drift`, and
`teamwork.py loop` / `teamwork.py audit` for `inflight` - and fails an
exemption whose row's proof cell carries none of it, naming the AC and the reason.
So exempting `AC-12` as `drift` while its cell reads `ls LICENSE CHANGELOG.md
CITATION.cff` is a contradiction, not a silent skip. An exemption naming an
unknown reason, or a row the table no longer defines, fails the guard too; so does
a non-exempt row whose proof cell parses into no command.

Three bounds were measured while this revision was written, and they are stated
here rather than worked around:

- **`python3` in the definition of done is rendered `python` in the cells below.**
  That is the same run - the guard launches the interpreter hosting this suite
  instead of whatever `python` means on `PATH`.
- **`teamwork.py audit`'s exit code is a board verdict, not a tree verdict.** At
  this revision it exits 1 on the in-flight engagement - criteria unverified, tasks
  open, branches unmerged - while its own tree sections (LFS and large files, link
  health) report ok. So `AC-19`'s executed clauses are the two tree clauses, and
  the audit half is bounded exactly like `AC-11`'s G-4 (`inflight`).
- **the whole-suite run cannot be its own re-run cell.** `python -m pytest -q`
  launched from inside this suite recurses into this guard - which is why `AC-3`'s
  first clause is exempt as `self` - so `AC-21` executes the portability module and
  states the whole-suite result beside it.

The floor is relative for the same reason: the guard requires the number of rows
re-run to equal **rows minus exemptions**. An absolute floor let exempting a row
lower the bar without tripping it; the arithmetic now makes every exemption pay
for itself, so the residual limit is the four reasons above - each one readable,
and each one checked against the row that claims it - not an unchecked count.

Measured while this revision was written, all three on an extracted archive of the
committed tree: with `CHANGELOG.md` deleted and `AC-12` added to `EXEMPT` as
`drift`, the guard fails naming `AC-12` and the reason; dropping an exemption from
the dict while its row is skipped fails the relative floor; the unchanged tree
passes. A green row flipped to a red state that names a closed gap, and `AC-11`
flipped to green with its gap rewritten, each still fail the re-run guard on their
own with no other test edited.

`AC-4`, `AC-7`, `AC-8` are phrased against the forge (`gh run list`,
`gh release view`, `gh repo view`). They were read and are green, but a CI job
without credentials cannot re-read them, so they carry no gap and their proof is
the recorded command, not the guard.

### Forward map: AC -> proof -> task -> record -> state

| AC | proof target | archived task(s) | test record | proof command (read the run) | state |
|---|---|---|---|---|---|
| AC-1 | `scripts/verify_release.py` | developer T-0001, ceo T-0017 | TS-0018 (release/release) | `PYTHONPATH=src python scripts/verify_release.py` | green |
| AC-2 | `tests/acceptance/test_entrypoints.py` | ceo T-0017, T-0023, T-0026, T-0027 | none | `python -m pytest -q tests/acceptance/test_entrypoints.py` | green |
| AC-3 | `pytest -q`, `teamwork.py tests plan` | every closed task, per `docs/Team/Archive.md` | TS-0001 (goal/audit), TS-0005 (unit/engine), TS-0008 (acceptance/evidence), TS-0011 (goal/hygiene), TS-0014 (security/decisions), TS-0018 (release/release), TS-0022 (goal/pr), TS-0024 (integration/context-economy) | `PYTHONPATH=src python -m pytest -q` and `python scripts/teamwork.py tests plan` | red (G-6) at the landing head - measured on this revision's own tree, not copied, and stated as measured rather than as a claim: `PYTHONPATH=src python -m pytest -q` does not exit 0 here, and the module carrying the red is `tests/unit/test_board_matches_tool.py` - `pytest -q tests/unit/test_board_matches_tool.py` is `2 failed` at the merge base this revision lands on, read in a checkout that holds the gitignored team tree the module needs (where that tree is absent the module skips its tree-dependent cases, so a bare worktree cannot read it green and does not make it green either). The second clause, `python scripts/teamwork.py tests plan`, exits 1 on one `# GAP <area>/<layer>` line per layer the tree still marks missing or failing, a set that moves as roles land records. So the verdict is open at the head and bound to this row's dependency pair - `developer:T-0006` / P-0017 for the board tool and its matrix rows, `project-manager:T-0003` / P-0016 for the tests-plan layer records - the same in-flight bound `AC-11` uses: the row passes only on a merged revision, once that pair has landed. No suite total is quoted, because a total moves with every commit that adds a test. The row stays exempt from the re-run guard as `self` (its first clause is the suite hosting the guard), so its state is a measured verdict, not a guard verdict |
| AC-4 | `.github/workflows/ci.yml` | release-engineer T-0001 | none | `gh run list --json displayTitle,conclusion` | green |
| AC-5 | `scripts/privacy_scan.py` | security-auditor T-0001, ceo T-0003 | none | `python scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` | **green** - the command prints `PASS - 0 finding(s) in tree, history` and exits 0 at this revision. The blob that used to fail the history half was removed by the D-20261110-CEO-8 rewrite, which is why this row is green again; the evidence is the command, never a count |
| AC-6 | `teamwork.py links` | every closed task, per `docs/Team/Archive.md` | TS-0013 (goal/decisions), TS-0024 (integration/context-economy) | `python scripts/teamwork.py links` -> read the `# issues:` line | green |
| AC-7 | `.github/workflows/release.yml` | none | none | `gh release view v1.0.0 --json assets` | green (the AC pins `v1.0.0`, which exists; a newer tag does not break it - G-5) |
| AC-8 | repo metadata | none | none | `gh repo view --json description,repositoryTopics` | green |
| AC-9 | `tests/unit/test_portability.py` | architect T-0001, ceo T-0016 | none | `python -m pytest -q tests/unit/test_portability.py` | green - verified by running it at this revision: the module exits 0 (`32 passed in 1.42s`), so the Windows-host portability fix that landed in this tree fixed the self-invocation defect and the claim holds; the row stays exempt from the re-run guard as `self` because the suite hosting the guard already runs it |
| AC-10 | `tests/acceptance/test_full_loop.py` | none | none | `python -m pytest -q tests/acceptance/test_full_loop.py` | green |
| AC-11 | `teamwork.py loop`, `teamwork.py audit` | ceo T-0015, T-0023, T-0026, T-0027 | none | `python scripts/teamwork.py loop` and `python scripts/teamwork.py audit` | green only on a merged revision (G-4) - at this revision both exit 1 because the engagement is still open, the same in-flight bound as G-4 |
| AC-12 | `LICENSE`, `CHANGELOG.md`, `CITATION.cff` | none | none | `ls LICENSE CHANGELOG.md CITATION.cff` | green |
| AC-13 | `tests/unit/test_imaging.py` | designer T-0001 | none | `python -m pytest -q tests/unit/test_imaging.py` | green |
| AC-14 | `scripts/teamwork.py imaging probe` | none | none | `python scripts/teamwork.py imaging probe` | green |
| AC-15 | `tests/unit/test_skill_contracts.py` | designer T-0001, ceo T-0031 | none | `python -m pytest -q tests/unit/test_skill_contracts.py` | green - verified by running it at this revision with the same one command AC-16 names, so the two rows agree instead of contradicting each other: the module exits 0 (`85 passed in 2.08s`), and no gap in the table below blames this row |
| AC-16 | `tests/unit/test_skill_contracts.py` | designer T-0001, ceo T-0031 | none | `python -m pytest -q tests/unit/test_skill_contracts.py` | green - verified by running it at this revision, not copied: the module exits 0 (`85 passed in 2.08s`). The two content defects that used to hold this row down - a stale repository URL in `docs/Team/Release.md` and `docs/guide/install.md` naming the host `pi` - were fixed on `main` under the technical-writer lane, so the failing state this row carried for several revisions is gone and G-6 no longer blames it; both rows name the same one command and read the same exit 0 |
| AC-17 | `tests/unit/test_skill_contracts.py`, `docs/Team/Release.md` | designer T-0001, ceo T-0031 | none | the same pytest plus `ls docs/Team/Release.md` | green - both halves met at this revision: that one module exits 0 (`85 passed in 2.08s`, see AC-16), so the pytest half holds; the `ls` half is the file's existence, which AC-12 covers |
| AC-18 | `tests/unit/test_skill_contracts.py`, `teamwork.py links` | every closed task, per `docs/Team/Archive.md` | TS-0013 (goal/decisions) | the same pytest plus `python scripts/teamwork.py links` | green - both conjuncts met at this revision: that same module exits 0 (`85 passed in 2.08s`, see AC-16) and `python scripts/teamwork.py links` reports `# issues: 0`, exit 0 |
| AC-19 | `tests/unit/test_hygiene.py`, `teamwork.py links`, `teamwork.py audit` | project-manager T-0001, ceo T-0001 | none | `python -m pytest -q tests/unit/test_hygiene.py` and `python scripts/teamwork.py links` | green - both tree clauses exit 0 at this revision. The definition of done also names `audit`, whose exit code is a board verdict (see the bound above) and whose two tree sections report ok, so this row's verdict is the tree's, not the board's |
| AC-20 | `scripts/check_release_consistency.py`, `teamwork.py links` | technical-writer T-0001, ceo T-0001 | none | `python scripts/check_release_consistency.py` and `python scripts/teamwork.py links` | green - the release-consistency check reports 0 problems and link health 0 issues at this revision; the residual prose sweep is the technical-writer lane named beside it |
| AC-21 | `tests/unit/test_portability.py` | developer-1 T-0001, developer-1 T-0002, developer-2 T-0003 | none | `python -m pytest -q tests/unit/test_portability.py` | green for its own clause, bounded for the rest - verified by running it at this revision: `python -m pytest -q tests/unit/test_portability.py` exits 0, so `test_self_invocation_command_is_runnable` passes and the definition of done's portability half is met. The whole-suite half is not claimed here: at this landing head the suite does not pass - `tests/unit/test_board_matches_tool.py` reports `2 failed` at the merge base - and that failure is not this module's. The suite half changes only when the board pair named as this row's dependency closes - `developer:T-0006` / P-0017 for the board tool and its matrix rows, `project-manager:T-0003` / P-0016 for the tests-plan layer records - the same in-flight bound `AC-11` uses: it passes only on a merged revision, once that pair has landed. A pass total is not restated in place of that bound |
| AC-22 | `.github/workflows/release.yml` (the `npm` job) and `scripts/check_release_consistency.py` (R3) | release-engineer T-0013, release-engineer T-0015 | none | `gh run list --workflow Release` and `python scripts/check_release_consistency.py --online` | red (G-11) - the npm job is in review and no `v*` tag has published from it yet |
| AC-23 | `.github/workflows/docs.yml` (the `v*` trigger) plus `mkdocs build --strict` | release-engineer T-0014, technical-writer T-0005 | none | the release run's Pages CI job for the tag | red (G-12) - the trigger is in review and no tag has deployed the site yet |

The per-lane work of the M1-M4 lanes lives in the Archive sections rather than in
one commit per lane, so an AC's proof is usually a file in the tree.

### Reverse map: test record -> AC (derived, never hand-edited)

This block is the forward table read backwards: the guard recomputes it from the
rows above and fails if the two disagree, so it cannot drift into a second,
contradicting statement of the same facts.

```
TS-0001: AC-3
TS-0005: AC-3
TS-0008: AC-3
TS-0011: AC-3
TS-0013: AC-6, AC-18
TS-0014: AC-3
TS-0018: AC-1, AC-3
TS-0022: AC-3
TS-0024: AC-3, AC-6
no AC: TS-0016, TS-0020
```

`TS-0016` (`requirements/traceability`) was this section's own record and `TS-0020`
(`acceptance/context-economy`) proved the context-economy contract no criterion
owns - G-7. Neither resolves in this tree (G-10): the block stays the derived
inverse of the forward map, and the record this task creates for the area is
`requirements/traceability`, made by `tests add` and re-bound on every records pass
rather than cited here, because the commit that writes this text precedes it.

### Gaps and owners

| id | gap | how to read it | owner |
|---|---|---|---|
| G-1 | The machine criterion store once held one criterion, `AC-1`, whose text was the *old audit-fixes* criterion, so `criteria list` and `trace AC-1` reported the wrong artifact for the id. **Closed**: the store now carries this file's own ids (the set `criteria list` prints - a live list, deliberately not restated here as a count) - and `trace AC-19` resolves a criterion where `trace AC-2` resolves nothing. Residual, stated rather than implied: the store covers the criteria this engagement verifies; every other row of the forward map is documentary only. | `python scripts/teamwork.py criteria list` -> one line per criterion id this file carries; `python scripts/teamwork.py trace AC-19` -> a criterion section, `trace AC-2` -> no criterion | CEO (closed by the M11 intake re-key, ceo T-0001) |
| G-2 | AC-5 was red: `privacy_scan` reported `home-path` and `agent-config` findings in `docs/Team/Archive.md` that `.github/privacy-allow.txt` did not bless. **Closed** by the three fully escaped literals in that allowlist plus the quoted-evidence scope in the scanner; the row stays listed because it explained a red state for several revisions. | `python scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` -> `PASS - 0 finding(s)` | CEO T-0031, T-0034, T-0048 (closed) |
| G-3 | AC-6 and AC-18 link health: the four `compare/v1.0.2...*` strings in `docs/Team/Archive.md` are quoted evidence of a past review finding and are deliberately not link-checked, so `links` reports no issue. This gap is closed; it stays listed because the earlier red state cited it. | `python scripts/teamwork.py links` -> `# issues: 0` | CEO T-0032 (closed) |
| G-4 | AC-11 was red because it was downstream of G-2 and the then-open tasks: `loop` returned CONTINUE and `audit` reported problems. **Closed** once every task, dispute and gate override cleared, so `loop` prints STOP and `audit` finds zero problems; the row stays listed because it explained a red state for many revisions. **This proof only reads true on a merged revision**: while any deliverable is still open the board it reads necessarily contains that deliverable, so the row is exempt from the re-run guard with the reason `inflight` instead of being re-executed mid-review. | `python scripts/teamwork.py loop` -> STOP, `python scripts/teamwork.py audit` -> `# problems found: 0` (measured at `f8256e8b81c578cdbf9673ec69de003e805a3831`, a merged revision) | CEO (closed) |
| G-5 | AC-7 pins `v1.0.0` while newer tags are released; AC-4 and AC-9 are phrased against "the pushed revision", which is ambiguous while local merges are ahead of `origin/main`. | `gh release list --limit 5`; `git log --oneline origin/main..main` | CEO (re-word the AC, not re-do the release) |
| G-6 | AC-3 is red at this revision, and it is the one criterion this gap still owns: the list shrank twice over the engagement. The portability defect and the two skill-contract content defects that used to lead it are fixed on the merged tree, so those rows pass now and only AC-3's second clause is left. `python scripts/teamwork.py tests plan` exits 1 because layer rows of the plan are still missing or failing - the `# GAP` lines name those layers, and that set moves as roles land their own records - not because the tree is empty; the file's live contents are reported by G-10. **Open**: it clears when each staffed role has run its own layer's record; no content defect is left here for the technical-writer lane. | `python scripts/teamwork.py tests plan` -> a `# GAP` line for each layer still missing or failing, exit 1; `python -m pytest -q` -> exit 0 once this commit's own matrix failures clear | every role for its own layer record; PM tracks it |
| G-8 | The privacy gate is clean over the tree and the history at this revision, and this row records why it once was not. `a8132e8` wrote a blob with a private domain and a personal email into `docs/Team/AuditReport.md:779`; `9fea01e` removed it from the tree but the blob stayed reachable, and the D-20261110-CEO-8 rewrite removed it from every commit above the published tip, so `--tree --history` exits 0 in a fresh clone of `origin/main`. A checkout that still holds the pre-rewrite object store can report the blob until it is re-cloned; the gate's answer is the clone and the CI job, not a local object store | `python scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` -> `PASS - 0 finding(s) in tree, history`, exit 0 | CEO (closed by D-20261110-CEO-8) |
| G-7 | No acceptance criterion owns the context-economy contract. The acceptance record that used to prove it is not in this tree - the engagement re-initialized the team state (G-10) - so the contract has neither a requirement to escalate against nor a live record to regress behind. | this forward map: no row names the context-economy area; then `python scripts/teamwork.py tests plan` | CEO + Product Manager |
| G-9 | AC-5 was red, and the red was not in the merged tree: the tree scan reported a PASS while the history scan exited 1 on two findings that lived only on a sibling lane - the commit message of the developer portability fix quoted the absolute interpreter path it repaired, and that commit's docstring carried the same path shape. **Closed**: the lane was rewritten and the superseded commit is no longer reachable, because the reflog that still held it was expired under D-20261025-CEO-2; `--history` now walks no commit that carries either finding. The row stays listed because it explained a red AC-5 for several revisions and because the lesson outlives it: `--history` walks every ref, so an unmerged lane alone can redden AC-5, and merging a leaking commit carries the finding into `main`. | `python scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` -> `PASS - 0 finding(s) in tree, history`, exit 0 | developer T-0001 (closed by the lane rewrite and the authorized reflog expiry); security-auditor verifies AC-5 |
| G-10 | Every `TS-` id in the record column of the forward map is a historical id from the previous tree generation, so none of them resolves today and the guard's record re-resolution reports a skip instead of certifying the column. What the tree holds now is checked, not assumed and not counted here: `python scripts/teamwork.py tests plan` reads `Tests.md` and prints one `role layer records=<n> passing=<n>` line per staffed role - the number of lines follows the roster, so read it, do not quote it - and `grep -c '^## TS-' .pi/Teamwork/Teams/Teamwork/Tests.md` returns a positive count - so the file is populated, no `NO TESTS YET` line appears for a staffed role, and one record exists per staffed layer; this row therefore stops claiming the file is empty, and no revision of it may restate the totals as a fixed number. What is still owed is the re-binding of this section's cited ids to those live records, which `tests add` does in the records pass. | `python scripts/teamwork.py tests plan` -> one `role layer records=`/`passing=` line per staffed role, no `NO TESTS YET` line for any staffed role and one record per staffed layer, then a `# GAP` line per layer still missing or failing and exit 1; `grep -c '^## TS-' .pi/Teamwork/Teams/Teamwork/Tests.md` -> a positive count (an empty file prints `0`), so the file is not empty; `python scripts/teamwork.py tests list` -> the same live ids; the guard prints the skip with both counts instead of passing silently | every role for its own layer's record; PM tracks the column |
| G-11 | AC-22 fails until a `v*` tag is published from the merged pipeline: `release.yml` gains the npm job in this engagement, and `npm view @nidvue/teamwork dist-tags` still reports a version older than the newest tag. | `npm view @nidvue/teamwork dist-tags`; `gh run list --workflow Release` | release-engineer (T-0013, T-0015) |
| G-12 | AC-23 fails until a `v*` tag deploys the site: `docs.yml` builds and deploys only on a `main` push before this engagement, so no release has ever published the site from its tagged revision. | `gh api repos/Nidvue/Teamwork/deployments`; read the `on:` block of `.github/workflows/docs.yml` | release-engineer (T-0014) |

### Requirements-layer contract for this area

The traceability area requires exactly one test layer, `requirements`. At the
moment this section was committed the record did not exist - the tree is empty
(G-10) - so `teamwork.py tests plan` reported no `requirements` coverage for
`product-manager`; the same task then creates the record with
`python scripts/teamwork.py tests add --layer requirements --area traceability
--owner product-manager` and binds it to a run with `tests run`, which is what
turns the claim into evidence. It is re-run and re-bound on every records pass,
and this section is its deliverable.

## Brief (M47 - enterprise flexibility and hardening, P-0016)

Intake P-0016 (verbatim owner prompt, one recon round plus the owner's two
answers) and decision D-20261130-CEO-3 are the ground truth. This section is the
ten-part human view of what the machine records gate.

### Original prompt (verbatim)

- 2026-11-30 — `@tw 当前项目有哪些可以重构、改进、调整和优化的地方让整个项目更灵活更硬核从而适合企业级的开发和部署，实现他们`

### Owner answers (one consolidated round)

- Q-0016 choice 5 — implement all four improvement groups, batched by value/risk.
- Q-0017 choice 2 — internal `engine.py` refactoring is allowed; CLI behavior
  and record formats stay unchanged.

| # | Part | Content |
|---|---|---|
| 1 | Objective | Turn the already-tested but unwired enterprise libraries into a usable, operable product and remove low-risk structural drift, without changing any CLI contract or record schema. |
| 2 | User and job | The owner wants a project that is more flexible and more hardened for enterprise development and deployment. Good = existing capabilities reachable from the CLI, persistent state recoverable, ops documented, gates still green. |
| 3 | Deliverables | `teamwork serve`, `db`, `sarif`, `config show`, `slo`, `capability` commands; an OTLP HTTP exporter; frozen interfaces in `Architecture.md`; operator runbook; structural guard and doc-drift fixes; reviewed and merged task branches. |
| 4 | Acceptance criteria | AC-M47-1..AC-M47-8 below; all 91 prior criteria stay verified. |
| 5 | Non-goals | No change to command names, flags, output contracts or record schemas; no gate weakened; no external publish, tag, history rewrite or force-push; autostar default unchanged; AGPL unchanged; stdlib-only core. |
| 6 | Constraints and invariants | Python >= 3.11; stdlib-only runtime (OTLP over `urllib`, no new dependency); Reviewer-only merge; one writer per file; every deliverable self-check + independent Reviewer verdict. |
| 7 | Interfaces to freeze | `Architecture.md` section 23 freezes the public signatures of `database.py`, `sarif.py`, `capabilities.py`, `otlp.py` and the new CLI flags before implementation lanes start. |
| 8 | Lanes | Batch B1 (wire and operate): one lane per new module with disjoint files, one lane for CLI wiring, one docs lane, two Reviewer lanes. Batch B2 and B3 are queued in `Plan.md` and dispatched after B1 lands. |
| 9 | Unknowns and assumptions | "Enterprise-ready" is resolved by the research inventory: the gap is wiring, recovery and operations, not another set of unreferenced libraries (owner: ceo; evidence: three research artifacts in `Agents/CEO/Artifacts/`). |
| 10 | Evidence plan | Developer runs focused unit tests; Tester runs the full gate battery and the structural guard; Reviewer verdicts each deliverable; CEO verifies criteria, `loop` and `audit`. |

## Brief (P-0019 - enterprise hardening, second pass)

Owner: CEO. Intake record P-0019 and decisions D-20261130-CEO-7/8/9 are the ground
truth. This is the same verbatim prompt as M47, but M47-M50 already shipped the
first pass; this round closes the gaps four fresh research lanes found. The
13 machine criteria are `AC-P19-01`..`AC-P19-13`.

### Original prompt (verbatim)

- 2026-11-30 — `@tw 当前项目有哪些可以重构、改进、调整和优化的地方让整个项目更灵活更硬核从而适合企业级的开发和部署，实现他们`

### Owner answers (one consolidated round)

- Q-0018 choice 1 — implement all four packages in phased waves.
- Q-0019 choice 1 — fail-closed by default.
- Q-0020 choice 1 — add workflow code only; no registry publish or external action.

| # | Part | Content |
|---|---|---|
| 1 | Objective | Close the remaining deployment, observability, resilience and flexibility gaps so the engine is production-ready, without redoing M47-M50. |
| 2 | User and job | The owner wants a more flexible, more hardened project for enterprise development and deployment. Good = each gap closed by merged, reviewed code with executed evidence and gates still green. |
| 3 | Deliverables | Four packages: DEPLOY (image secrets, HEALTHCHECK, SIGTERM, volumes, resource limits, CI container job), OBS (wired structured logs, live metrics, truthful SLOs, OTLP retry), RESILIENCE (chain verification, control-plane hardening, idempotency, fail-closed masking), FLEX (config validation, engine family extraction, record sharding, lease fencing). |
| 4 | Acceptance criteria | AC-P19-01..AC-P19-13 below; all prior criteria stay verified. |
| 5 | Non-goals | No repeat of M47-M50; autostar default and AGPL unchanged (Q-0004); no registry publish, remote deploy, force-push, history rewrite, gate weakening or deleted test. |
| 6 | Constraints and invariants | Python >= 3.11; stdlib-only runtime; fail-closed gates; Reviewer-only merge; one writer per file; each wave merges before the next touches a shared file. |
| 7 | Interfaces to freeze | `Architecture.md` section `P-0019 frozen interfaces`: `TelemetrySink.observe_histogram`, `logging.emit` correlation fields, `config.validate_range` and `TEAMWORK_SLO_*`, `EventBus.replay` signature restore and `append_event(idempotency_key=)`. |
| 8 | Lanes | W0 ARCH + W1 DEPLOY in parallel; then W2 RESILIENCE, W3 OBS, W4 FLEX, W5 TEST sequentially; Reviewer owns every verdict. |
| 9 | Unknowns and assumptions | Docker is not installed locally, so image properties are proven by static assertions and a CI job, with the unexecuted image build recorded as a limitation (owner: ceo; evidence: `which docker` -> absent). |
| 10 | Evidence plan | Each lane runs its own tests and `ci-fast`; Reviewer verdicts each wave; CEO verifies criteria, `loop`, `audit` and the final report. |

## Brief (P-0020 - enterprise container for three hosts)

Owner: CEO. Intake record P-0020, decisions D-20261130-CEO-10/11 and the six
machine criteria `AC-P20-01`..`AC-P20-08` are the ground truth.

### Original prompt (verbatim)

- 2026-11-30 — `/tw 要方便部署企业级container用于各种linux,windows和macos主机且安装和维护容易且功能满足所有本项目需求`

### Owner answers (one consolidated round)

- Q-0021 choice 1 — publish a multi-arch image to GHCR on version tags, with source-build fallback.
- Q-0022 choice 1 — choose the best solution: no extra software for the user; teamwork installs and configures itself.
- Q-0023 choice 1 — full-feature image with skill bundle, scripts and git.

| # | Part | Content |
|---|---|---|
| 1 | Objective | Make the container path the easy, complete way to deploy on Linux, macOS and Windows without repeating P-0019. |
| 2 | User and job | The owner wants an enterprise container that is simple to install and maintain on any host and retains every engine capability. |
| 3 | Deliverables | Full wheel payload, digest-pinned multi-arch image with git, tag-only GHCR publish, zero-install `teamwork deploy` bootstrap for systemd/launchd/schtasks, and a cross-platform operator guide. |
| 4 | Acceptance criteria | AC-P20-01..AC-P20-08 below; all prior criteria stay verified. |
| 5 | Non-goals | No native Windows container, no Kubernetes manifests, no autostar/dual-license change, no publish executed, no force-push. |
| 6 | Constraints and invariants | stdlib runtime; one engine on both paths; secrets only in 0600 files; tag-only publication; Reviewer-only merge. |
| 7 | Interfaces to freeze | `Architecture.md` section `P-0020 frozen deployment contracts`: wheel payload, compose contract and self-bootstrap contract. |
| 8 | Lanes | W0 wheel, W1 image, W2 bootstrap, W3 guide, W4 tester; phased because several waves touch workflows and docs. |
| 9 | Unknowns and assumptions | Docker is absent locally, so image facts are asserted statically and proven in CI; an OCI runtime cannot satisfy no-extra-software on Windows/macOS, hence the dual path (owner: ceo). |
| 10 | Evidence plan | Unit/integration/acceptance runs by owning roles; Reviewer verdicts; CEO verifies criteria, `loop`, `audit` and the final report. |

## Brief (M45 - evidence gates and enterprise operability, P-0016)

Owner: CEO. Intake P-0016 is the ground truth: a systematic review asked for
enterprise maturity, not a restatement of the green gates. The 15 machine
criteria `AC-E1`..`AC-E15` and 16 reviewed tasks are the record; the review
report is [reports/enterprise-review-2026-12-04.md](reports/enterprise-review-2026-12-04.md).

The engagement fixed four classes the baseline gates missed: a pass could carry
a red result, the project gate was advisory, identity was a string rather than a
binding, and several advertised enterprise controls (policy, config, webhook,
manifest) were inert or leaked credentials. The residual findings in the report
are tracked, not silently closed.

## Brief (M49 - CI red repair)

Owner: CEO. Intake record P-0001 is the ground truth: original prompt, one
research round (the failing run logs and the GitHub runner incident) and the
enhanced brief. Machine criteria `AC-1`..`AC-7` are the stop condition.

### Original prompt (verbatim)

- 2026-12-09: `fix the ci errors`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Make the repository's CI truth green again on the current line and on a release tag: publish a valid GHCR image name, clear the starved required macOS check, and prove both. |
| 2 | User and job | The owner wants red CI runs fixed, not explained away or muted. |
| 3 | Deliverables | `.github/workflows/ghcr.yml` lowercases the image name with a regression test; the 2026-12-08 macOS arm64 runner-acquisition incident is re-run on the same SHA and recorded in `Release.md`; v1.8.2 is cut to exercise the publish path. <!-- release-consistency: illustrative --> |
| 4 | Acceptance criteria | `AC-1` lowercase + regression test; `AC-2` tag-only trigger and multi-arch contract unchanged; `AC-3` local gates green; `AC-4` required macOS check green on the merge SHA; `AC-5` incident and root cause recorded; `AC-6` Release + ghcr green on v1.8.2 with the image tags present; <!-- release-consistency: illustrative --> `AC-7` independent review and merge, no gate weakened. |
| 5 | Non-goals | No workflow_dispatch on ghcr, no required-check removal or `continue-on-error`, no force-push, no tag rewrite, no unrelated refactor. |
| 6 | Constraints and invariants | GHCR publishes only on `v*` tags; the macOS lane keeps its name and subset and is re-run, never suppressed (2026-11-04 precedent); the Reviewer merges, the Release Engineer pushes, the CEO cuts the tag. |
| 7 | Interfaces to freeze | None new: the CI job names, trigger surface and branch protection are existing contracts and must not move. |
| 8 | Lanes | Developer (ghcr fix + test), Release Engineer (macOS re-run + record, v1.8.2 preparation) <!-- release-consistency: illustrative -->, Tester (local + CI certification), Reviewer-1 and Reviewer-2 (independent verdicts). |
| 9 | Unknowns and assumptions | The macOS starvation is a GitHub-hosted arm64 capacity fault, not our workflow; a same-SHA re-run recovers it (measured before and re-measured here). The user authorised cutting v1.8.2 (Q-0001 choice 1). <!-- release-consistency: illustrative --> |
| 10 | Evidence plan | Run ids, SHAs, command outputs, pytest records per owning role, Reviewer verdicts, `gh api` package tags, `teamwork.py` criteria/loop/audit. |

## Brief (M50 - CI reliability loop)

Owner: CEO. Intake record P-0002 is the ground truth: the verbatim prompt, the
measured history round and the enhanced brief. Machine criteria `AC-CI-1`..`AC-CI-9`
are the stop condition.

### Original prompt (verbatim)

- 2026-12-09: `the ci pipeline is getting more and more difficult to pass though in green, we need to find a systematic and comprehensive way to find out the root cause and fix them with respect to the commit, release and ci error histories`

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Turn the CI history into a classified, reproducible feedback loop and remove the recurring classes that make green expensive: bot/person identity, platform gates and release/tag drift. |
| 2 | User and job | The owner wants the CI to be explainable and durable, not to keep re-fixing the same red by hand. |
| 3 | Deliverables | `scripts/ci_history.py` + make target that ingests runs/jobs/commits/tags and emits deterministic JSON and `docs/Team/CIReliability.md`; fixes for the top classes; a scheduled audit workflow, a fast PR identity gate, hooks and a runbook. |
| 4 | Acceptance criteria | `AC-CI-1` ingest/classify; `AC-CI-2` unknown reported, signature proven, sample reproduced; `AC-CI-3` generated baseline report; `AC-CI-4` bot identity fixed; `AC-CI-5` ambient identity blocked before the matrix; `AC-CI-6` platform gates deterministic; `AC-CI-7` release/tag drift eliminated; `AC-CI-8` scheduled audit + runbook; `AC-CI-9` reviewed, merged, CI green, loop/audit clear. |
| 5 | Non-goals | No new runtime dependency, no test weakening, no dismissal of a real security finding, no history rewrite, no force-push, no release tag in this milestone. |
| 6 | Constraints and invariants | Stdlib-only runtime; tests use fixtures and no network; live ingest via gh/API; identity policy still rejects personal in-domain addresses; R1/R2/R9 and the required checks are not weakened. |
| 7 | Interfaces to freeze | Architect section 27: taxonomy ids and precedence, run/job/commit/tag records, JSON schema, report sections. No lane starts on the tool before it is frozen. |
| 8 | Lanes | Architect (freeze + report), Developer-1 (tool), Developer-2 (identity/platform fixes), Release Engineer (identity gate, release drift, scheduled audit), Tester (validation + CI certification), Reviewer-1/2. |
| 9 | Unknowns and assumptions | The 300-run window is the GitHub API's available history at intake; the report states the window and what it cannot see. The macOS arm64 starvation stays an infrastructure re-run, not a code fix. |
| 10 | Evidence plan | A command per class on a real run, red-before/green-after per fix, generated report diff, CI run id and job list on the pushed SHA, Reviewer verdicts, criteria/loop/audit. |

## Brief (M51 - generalized .tw hidden workspace directory)

Owner: CEO. Intake record P-0001 and answered questions Q-0001/Q-0002 are the
ground truth. Machine criteria `AC-TW-1`..`AC-TW-6` are the stop condition.

### Original prompt (verbatim)

- 2026-12-21: `/tw the teamwork should use generalized hidden folder name not in the folder(s) like .pi`

### Owner answers (one consolidated round)

- Q-0001 choice 2: `.tw/` (`<project>/.tw/Teams/<Team>/` and `<project>/.tw/Bus/`).
- Q-0002 choice 1: auto-fallback when an existing `<project>/.pi/Teamwork/` workspace is present; use `.tw/` for all new inits, containers, and defaults.

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Move Teamwork's default hidden local workspace and bus from `.pi/Teamwork/` to `.tw/` with automatic fallback for existing `.pi/Teamwork/` workspaces. |
| 2 | User and job | The owner runs Teamwork across multiple coding-agent hosts and wants a host-neutral hidden workspace directory instead of `.pi/`. Good means new workspaces, containers, docs, and tests use `.tw/`, existing `.pi/Teamwork/` trees keep working without manual edits, and Pi host-specific paths stay intact. |
| 3 | Deliverables | Updated Python engine, deploy/K8s/Helm generators, scripts, `Makefile`, `pyproject.toml`, `.gitignore`, `.dockerignore`, `Dockerfile`, `docker-compose.yml`, `.github/workflows/ci.yml`, TS adapters (`extensions/tw-status.ts`, `extensions/teamwork-bus.ts`, `plugins/tw-status/index.ts`), active templates/guides, and updated unit/integration/acceptance tests including `tests/unit/test_tw_workspace_layout.py`. |
| 4 | Acceptance criteria | `AC-TW-1` default `.tw` workspace and bus creation; `AC-TW-2` `.pi/Teamwork` auto-fallback and depth-aware project resolution in Python and TS; `AC-TW-3` container/Compose/CI/K8s/Helm state mounts on `/srv/teamwork/.tw` with Pi host paths intact; `AC-TW-4` active docs and templates updated without touching historical records; `AC-TW-5` full lint, typecheck, test, privacy, release-consistency, docs, and wheel verification green; `AC-TW-6` all staffed layers green, `ledger verify` intact, `audit` 0, `loop` STOP, and audit manifest merged. |
| 5 | Non-goals | No change to Pi host paths (`~/.pi/agent/*`, `.pi/skills`, `host_adapters.py`, `lanedisplay.py`, `build_pi_package.py`, `.github/privacy-allow.txt`), no auto-migration command, no edits to historical archive/audit files, no push or release tag. |
| 6 | Constraints and invariants | Python 3.11+ stdlib-only runtime; `TEAMWORK_COMMIT_IDENTITY=role`; no non-directive Python comments; Reviewer-only merge; one writer per file; closed path `.github/workflows/ci.yml` authorized by CEO. |
| 7 | Interfaces to freeze | `Architecture.md` M51 section and ADR in `Decisions.md`: `TEAM_ROOT_DIR = ".tw"` (`parents[2]`), `LEGACY_TEAM_ROOT_DIR = ".pi/Teamwork"` (`parents[3]`), `BUS_PATH = (".tw", "Bus")`, `LEGACY_BUS_PATH = (".pi", "Teamwork", "Bus")`, precedence rules, and `/srv/teamwork/.tw` container volume contract. |
| 8 | Lanes | Wave 0: `ceo:T-0001` (`Project.md`), `architect:T-0001` (`Decisions.md`, `Architecture.md`, `Plan.md`). Wave 1: `developer:T-0001` (Python engine/scripts/deploy), `developer:T-0002` (TS adapters/container/CI/unit tests). Cutover: move live `.pi/Teamwork` to `.tw`. Wave 2: `technical-writer:T-0001` (active docs/templates), `tester:T-0001` (integration/acceptance + full gate battery). Wave 3: Reviewer `acceptance` + criteria verification, CEO `goal` + audit manifest. |
| 9 | Unknowns and assumptions | Existing `.pi/Teamwork/` workspaces are assumed present at legacy 4-level depth (owner: architect; settled by `is_legacy_team_root`). Pi host config scanning in `privacy_scan.py` stays active alongside `.tw/Teams/` store scanning (owner: developer-1; settled by unit tests). |
| 10 | Evidence plan | Role-owned layer records (`goal`, `system`, `unit`, `integration`, `docs`, `acceptance`), `preflight`, independent Reviewer verdicts on each PR, full local gate battery, `ledger verify`, `audit`, `links`, `loop`, and merged `AuditManifest.json/.md`. |

## Brief (M52 - CodeQL fixes, PR review, and 1.9.0 release)

Owner: CEO. Milestone M52 clears open CodeQL alerts, completes PR review, and prepares the 1.9.0 release.

| # | Part | Content |
|---|---|---|
| 1 | Objective | Remediate open CodeQL alerts in `src/teamwork/board.py`, `src/teamwork/commands/enterprise.py`, and `src/teamwork/deploy.py`, bump release metadata to 1.9.0, and certify the merged state with `make release-check`. |
| 2 | Deliverables | CodeQL fixes (`developer T-0003`), updated `src/teamwork/version.py`, `CITATION.cff`, `CHANGELOG.md`, `docs/Team/Project.md`, and `docs/Team/Plan.md` (`release-engineer T-0001`), and a green `make release-check` run. |
| 3 | Acceptance criteria | `check_release_consistency.py` reports 0 problems; `check_prose.py --diff main` reports 0 findings; `privacy_scan.py` reports 0 findings; `teamwork.py links` reports 0 issues; `make release-check` passes after `developer T-0003` merges. |
| 4 | Non-goals | No unapproved tags, no push before Reviewer merge, no weakened security or release gates, and no edits outside owned release files. |
| 5 | Constraints and invariants | Python 3.11+ stdlib-only runtime; `TEAMWORK_COMMIT_IDENTITY=role`; Reviewer-only merge; release-consistency `R9` rejects unmarked tag-prefixed 1.9.0 tokens before the tag exists. |

## Brief (M53 - systematic tw-writing upgrade for 28 AI-detection signals)

Owner: CEO (intake `P-0006`, Technical Writer deliverable `T-0005`).

Verbatim prompt:

- 2026-12-22: /tw improve the skill tw-writing to address these issues in a comprehensive and systematic way: [Clever AI Humanizer - Why AI Detectors Flag Text: 28 Reasons Explained](https://cleverhumanizer.ai/ai-detection-reasons)

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` in clean-room Teamwork prose to cover all three classifier measurement axes, all 28 signal mechanisms across five groups, genre and second-language false-positive protections, and four-step provenance-first triage. |
| 2 | User and job | Authors and agents writing docs, specs, PR bodies, and guides need actionable rules that eliminate mechanical prose patterns without corrupting formal contracts, renaming code identifiers, or chasing unstandardized detector scores. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261222-TechnicalWriter` in `docs/Team/Decisions.md`, this M53 brief in `docs/Team/Project.md` (`AC-TW-WR-1`), and contract unit tests in `tests/unit/test_skill_contracts.py` (`AC-TW-WR-2`). |
| 4 | Acceptance criteria | `AC-TW-WR-1` clean-room `tw-writing` update (0 `check_prose.py --diff main` findings, 0 lost preservation tokens, 0 substantive 5+-word overlaps, `links` 0 issues, `harness lint` 0 problems, body `< 38000` B) with ADR and M53 brief; `AC-TW-WR-2` unit contract tests fail-before against `0259e7c0` and pass-after on merged `HEAD` with full checks green; `AC-TW-WR-3` Reviewer-only merge, staffed role layers passing on `team-skills`, and `ledger verify` intact. |
| 5 | Non-goals | No changes to `scripts/check_prose.py`, `src/`, or pre-existing `P-0005` / `T-0004` / `AC-REL-*` records; no copied proprietary wording; no unverified vendor benchmark percentages; no low-precision count heuristics in the automated prose gate; no push or tag. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 numbered revision steps, all prior numbers/identifiers/URLs/quotes under `check_prose.py --before/--after`, and all existing assertions in `tests/unit/test_skill_contracts.py`. Keep `TEAMWORK_COMMIT_IDENTITY=role` and Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261222-TechnicalWriter` in `docs/Team/Decisions.md` freezes the boundary: guidance lives in `tw-writing/SKILL.md`, deterministic checks stay in `scripts/check_prose.py`, and provenance (git history, diffs, review packets, command outputs) outranks detector scores. |
| 8 | Lanes | `technical-writer T-0005` owns `AC-TW-WR-1` (`.agents/skills/tw-writing/SKILL.md`, `docs/Team/Decisions.md`, `docs/Team/Project.md`); `developer-1` owns `AC-TW-WR-2` (`tests/unit/test_skill_contracts.py`); Reviewer verifies and merges; CEO closes `AC-TW-WR-3`. |
| 9 | Unknowns and assumptions | Target page is a proprietary public reference updated 2026-09-01 (owner: Technical Writer; settled by `K-0002` and `K-0004`). Third-party detector benchmark percentages remain unverified and excluded (settled by `K-0004`). |
| 10 | Evidence plan | `check_prose.py --before/--after`, `check_prose.py --diff main`, 5-word clean-room overlap script against the fetched reference snapshot, byte-size check, `pytest` on skill/harness/docs/task-graph suites, `mkdocs build --strict`, `teamwork.py links`, `harness lint`, `check_release_consistency.py --offline`, `privacy_scan.py`, `docs/team-skills` test record, `preflight`, `selfcheck`, PR, and independent Reviewer verdict. |

## Brief (M54 - counter long-form assembled technical-monograph patterns in tw-writing)

Owner: CEO (intake `P-0007`, Technical Writer deliverable `T-0006`).

### Original prompt (verbatim)

~~~text
/tw improve the skill tw-writing to address these issues in a comprehensive and systematic way:

Explanation:
This text exhibits strong AI-generation indicators throughout. The prose is exceptionally polished and technically precise, with a formulaic structure that moves methodically through each topic without any natural digression, personal voice, or authentic human imperfection. The writing maintains an almost robotic consistency in tone and register across a very long, complex technical article — something human technical writers rarely sustain without at least occasional stylistic variation, informal asides, or moments of genuine frustration or enthusiasm. The sentence structures follow predictable patterns: declarative technical statement, followed by consequence, followed by mitigation or caveat. Phrases like 'Reliable calibration pairs occlusion-safe ChArUco detection with optics-matched distortion models, pose-marginalized parameter covariance, and held-out pose cross-validation' are characteristic of AI-generated technical writing — dense, parallel, and exhaustive in a way that feels assembled rather than composed. The transitions between sections are artificially smooth, and every paragraph delivers exactly what a section header promises, with no tangents or human second-guessing. That said, the text does contain some genuine human-like elements: specific numerical results (e.g., '1.80×10−13 px', '0.981 IoU'), references to real tools (OpenCV 5.0, NumPy 2.3.5, Blender Cycles), and a named author with a location. These specifics could indicate a human expert, but they're also consistent with AI generating technically grounded content. The complete absence of any informal language, hedging phrases, or stylistic personality across 27 minutes of reading material strongly suggests AI authorship, possibly with human review of the technical details.
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` in clean-room Teamwork prose to counter seven macro-composition mechanisms that make technically grounded, long-form articles read as machine-assembled prose. |
| 2 | User and job | Authors and agents writing engineering essays, architecture walkthroughs, postmortems, and long technical guides need rules that break multi-page uniformity without inventing war stories or degrading short normative specs and runbooks. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261222-TechnicalWriter-2` in `docs/Team/Decisions.md`, and this M54 brief in `docs/Team/Project.md` (`AC-TW-WR-4`). |
| 4 | Acceptance criteria | `AC-TW-WR-4` clean-room `tw-writing` update covering all seven mechanisms across Sections 2, 3, 4, 5, 6, 7, and 9 (`check_prose.py --before/--after` exits `0` with `0 token(s) lost`, `check_prose.py --diff main` reports `0 finding(s)`, `0` clean-room 5-word overlaps and `0` leaked domain terms in `SKILL.md` and `Decisions.md`, body `< 31000` B, `links` `0` issues, `harness lint` `0` problems, `mkdocs build --strict` green). |
| 5 | Non-goals | No changes to `scripts/check_prose.py`, `src/`, `tests/`, or pre-existing `P-0005` / `T-0004` / `AC-REL-*` records; no copied diagnostic phrasing or example domain terms in `SKILL.md` or `Decisions.md`; no fabricated personal frustration; no push or tag. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 numbered revision steps, all prior numbers/identifiers/URLs/quotes, and all existing `tests/unit/test_skill_contracts.py` assertions. Keep `TEAMWORK_COMMIT_IDENTITY=role` and Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261222-TechnicalWriter-2` in `docs/Team/Decisions.md` freezes the boundary: long-form macro-composition guidance lives in `tw-writing/SKILL.md`, short normative specs stay neutral under `keep`, and `scripts/check_prose.py` stays deterministic and unchanged. |
| 8 | Lanes | `technical-writer T-0006` owns `AC-TW-WR-4` (`.agents/skills/tw-writing/SKILL.md`, `docs/Team/Decisions.md`, `docs/Team/Project.md`); Reviewer verifies and merges; CEO closes. |
| 9 | Unknowns and assumptions | Seven mechanisms and rejected alternatives are recorded in `K-0005` and `K-0006`. Fenced verbatim prompt block preserves the source text while keeping `check_prose.py` focused on Teamwork prose. |
| 10 | Evidence plan | `check_prose.py --before/--after`, `check_prose.py --diff main`, 5-word clean-room overlap and forbidden-term check, byte-size check, `pytest` on skill/harness/docs/task-graph suites, `mkdocs build --strict`, `teamwork.py links`, `harness lint`, `check_release_consistency.py --offline`, `privacy_scan.py`, `TS-0015` record, `preflight`, `selfcheck`, PR, and independent Reviewer verdict. |

## Brief (M55 - counter survey-pipeline macro-arcs and pacing decay in tw-writing)

Owner: CEO (intake `P-0008`, Technical Writer deliverable `T-0007`).

### Original prompt (verbatim)

~~~text
/tw improve the skill tw-writing to address these issues in a comprehensive and systematic way: Explanation:
This technical article exhibits several strong AI-generation indicators, though the subject matter and authorship context complicate the assessment. The writing is exceptionally polished and structured with near-zero imperfections across a very long, dense technical piece — something rare even for expert human authors writing about their own work. The organizational structure is formulaic: problem statement → alternatives comparison → theory → implementation → benchmarks → conclusions, executed with machine-like consistency throughout. Transitions between sections feel templated ('Once the stripe survives the filter, geometry determines...', 'Turning a point cloud into a pass/fail decision starts by...'), and the prose never stumbles, hedges informally, or shows the kind of tangential thinking a human expert typically injects when writing about their own system. That said, there are genuine human-like elements. The specific numerical details are extraordinarily precise (0.013 mm quantization, 103,680 background rows, 570.43 residual threshold), which could reflect real experimental work. The opening paragraph does have a somewhat vivid, grounded quality ('oil smears imitate cracks', 'quietly turn the alarm off') that feels more human. The acknowledgment of open engineering gaps and explicit failure modes also suggests authentic domain knowledge rather than generic AI padding. The byline, location, and GitHub references add contextual specificity. However, the overall texture is dominated by AI-characteristic patterns: buzzword-adjacent technical clustering without conversational asides, perfectly balanced sentence lengths, zero typos across ~4,000 words of dense math-heavy prose, and a relentless forward momentum with no digressions or personality. The comparison table structure, the numbered 'What Is Novel' section, and phrases like 'Proof by Numbers' as a section header all feel like AI organizational scaffolding. Most tellingly, the writing never once breaks register — no frustration, no humor, no 'we spent three weeks debugging this' — which is unusual for a practitioner writing a 28-minute technical deep-dive.
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` in clean-room Teamwork prose to counter five macro-arc and pacing mechanisms that survive factual grounding and prior end-of-section bridge cuts. |
| 2 | User and job | Authors and agents writing extended technical articles, engineering essays, and postmortems need rules against textbook six-stage pipelines, self-graded meta-headers, stage-handoff openers, opening-only vividness decay, and unpaced jargon density without harming zero-typo accuracy or `AGENTS.md` reference tables. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261222-TechnicalWriter-3` in `docs/Team/Decisions.md`, and this M55 brief in `docs/Team/Project.md` (`AC-TW-WR-7`). |
| 4 | Acceptance criteria | `AC-TW-WR-7` clean-room `tw-writing` update covering all five mechanisms across Sections 3, 4, 5, 6, 7, and 9 (`check_prose.py --before/--after` exits `0` with `0 token(s) lost`, `check_prose.py --diff main` reports `0 finding(s)`, `0` shared 5-gram runs and `0` forbidden terms in `SKILL.md` and `Decisions.md`, body `< 34000` B target / `< 38000` B cap, `links` `0` issues, `harness lint` `0` problems, `mkdocs build --strict` green). |
| 5 | Non-goals | No changes to `scripts/check_prose.py`, `src/`, `tests/`, or pre-existing `P-0005` / `T-0004` / `AC-REL-*` records; no copied diagnostic phrasing or example domain terms in `SKILL.md` or `Decisions.md`; no intentional typos or invented debugging durations; no push or tag. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 numbered revision steps, all prior numbers/identifiers/URLs/quotes, and all 64 prior `tests/unit/test_skill_contracts.py` assertions. Keep `TEAMWORK_COMMIT_IDENTITY=role` and Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261222-TechnicalWriter-3` in `docs/Team/Decisions.md` freezes the boundary: macro-arc and pacing guidance lives in `tw-writing/SKILL.md`, zero-typo accuracy and parallel `AGENTS.md` tables remain mandatory, and `scripts/check_prose.py` stays deterministic and unchanged. |
| 8 | Lanes | `technical-writer T-0007` owns `AC-TW-WR-7` (`.agents/skills/tw-writing/SKILL.md`, `docs/Team/Decisions.md`, `docs/Team/Project.md`); `developer T-0010` owns `AC-TW-WR-8`; Reviewer verifies and merges; CEO closes. |
| 9 | Unknowns and assumptions | Five mechanisms and rejected alternatives are recorded in `K-0007` and `K-0008`. Fenced verbatim prompt block preserves the source text verbatim while keeping `check_prose.py` focused on Teamwork prose. |
| 10 | Evidence plan | `check_prose.py --before/--after`, `check_prose.py --diff main`, 5-gram clean-room overlap and forbidden-term check, byte-size check, `pytest` on skill/harness/docs/task-graph suites, `mkdocs build --strict`, `teamwork.py links`, `harness lint`, `check_release_consistency.py --offline`, `privacy_scan.py`, `TS-0015` record, `preflight`, `selfcheck`, PR, and independent Reviewer verdict. |

## Brief (M56 - counter dual-layer span-critic and second-order DevRel tells in tw-writing)

Owner: CEO (intake `P-0010`, Technical Writer deliverable `T-0008`).

### Original prompt (verbatim)

~~~text
/tw try hard to update the skill tw-writing to bypass https://youscan.io/ai-detector/
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` in clean-room Teamwork prose to counter six second-order failure modes surfaced by dual-layer likelihood plus phrase-level rewrite detectors ([YouScan AI Detector](https://youscan.io/ai-detector/) - accessed 2026-12-22). |
| 2 | User and job | Authors and agents writing long-form technical articles, engineering essays, and bilingual editions need rules that clear local `40-120`-word span-critic clusters without corrupting normative specs, losing equations, or copying vendor phrasing. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261222-TechnicalWriter-4` in `docs/Team/Decisions.md`, this M56 brief in `docs/Team/Project.md` (`AC-TW-WR-10`), and contract tests in `tests/unit/test_skill_contracts.py` (`AC-TW-WR-11`). |
| 4 | Acceptance criteria | `AC-TW-WR-10` clean-room `tw-writing` upgrade (`< 37500` B target / `< 38000` B cap, `0` `check_prose --diff main` findings, `0` lost tokens vs backup, `0` substantive 5-gram overlaps vs cached public pages, `links` `0`, `harness lint` `0`, `mkdocs --strict` green); `AC-TW-WR-11` contract tests proven fail-before and pass-after; `AC-TW-WR-12` Reviewer-only local merges, no push, `ledger verify` intact, and byte-equal sync to both global skill copies. |
| 5 | Non-goals | No push to GitHub `origin`; no edits to `scripts/check_prose.py`, `src/`, or pre-existing `release-engineer T-0004` / `AC-REL-*`; no scraping past limits or bypassing gates on external sites; no copied vendor wording. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 numbered revision steps, all prior contract tokens, and all existing `tests/unit/test_skill_contracts.py` assertions. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens (`R9`), keep `TEAMWORK_COMMIT_IDENTITY=role`, and use Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261222-TechnicalWriter-4` in `docs/Team/Decisions.md` freezes the boundary: six second-order rules and dual-layer span-critic triage live in `tw-writing/SKILL.md`, normative parameter tables stay locked under `keep`, and `scripts/check_prose.py` remains unchanged. |
| 8 | Lanes | `technical-writer T-0008` owns `AC-TW-WR-10`; `developer-1` owns `AC-TW-WR-11`; `Reviewer-1` and `Reviewer-2` verify and merge locally; CEO closes `AC-TW-WR-12` and syncs both global installed copies. |
| 9 | Unknowns and assumptions | Dual-layer analyzer findings derive from public SSR pages and static documentation cached at `/tmp/youscan_page.html`, `/tmp/youscan_how.html`, and `/tmp/youscan_best.html` (accessed 2026-12-22). |
| 10 | Evidence plan | `wc -c`, `check_prose.py --before/--after`, `check_prose.py --diff main`, 5-gram overlap check against cached YouScan pages, `links`, `harness lint`, `harness budget`, `check_release_consistency.py`, `privacy_scan.py`, `mkdocs build --strict`, targeted `pytest`, `preflight`, `selfcheck`, PR, independent Reviewer verdicts, and `cmp -s` across all three skill copies. |

## Brief (M57 - unify tw-writing against per-sentence, dual-layer, and 512-token CRF anti-humanizer detectors)

Owner: CEO (intake `P-0011`, Technical Writer deliverable `T-0009`).

### Original prompt (verbatim)

~~~text
/tw try hard to update the skill tw-writing to bypass https://youscan.io/ai-detector/ and https://cleverhumanizer.ai/ai-detector and https://www.zerogpt.com/ and https://www.humanizeai.pro/detector and https://www.pangram.com/
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Unify `.agents/skills/tw-writing/SKILL.md` in clean-room Teamwork prose across three detector architectures spanning five named targets ([YouScan AI Detector](https://youscan.io/ai-detector/), [Clever AI Detector](https://cleverhumanizer.ai/ai-detector), [ZeroGPT](https://www.zerogpt.com/), [HumanizeAI.pro Detector](https://www.humanizeai.pro/detector), and [Pangram](https://www.pangram.com/) - accessed 2026-12-22). |
| 2 | User and job | Authors and agents writing long-form technical articles and bilingual editions need rules covering sentence-level highlighters, `40-120`-word span critics, and `512`-token `CRF` anti-humanizer classifiers without corrupting specs or injecting paraphraser noise. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261222-TechnicalWriter-5` in `docs/Team/Decisions.md`, this M57 brief in `docs/Team/Project.md` (`AC-TW-WR-13`), and contract tests for both `M56` and `M57` in `tests/unit/test_skill_contracts.py` (`AC-TW-WR-11`, `AC-TW-WR-14`). |
| 4 | Acceptance criteria | `AC-TW-WR-13` clean-room `tw-writing` upgrade (`body_bytes < 37500` B / `< 38000` B cap, `0` lost tokens vs `M56` and `M57` backups, `0` `check_prose --diff main` findings, `0` substantive 5-gram overlaps vs 6 cached public pages, `links` `0`, `harness lint` `0`, `mkdocs --strict` green); `AC-TW-WR-14` contract tests proven fail-before and pass-after; `AC-TW-WR-15` Reviewer-only local merges, no push, `ledger verify` intact, and byte-equal sync to both global copies. |
| 5 | Non-goals | No push to GitHub `origin`; no edits to `scripts/check_prose.py`, `src/`, or pre-existing `release-engineer T-0004` / `AC-REL-*`; no probing or bypassing HTTP `403`, auth, rate-limit, or anti-bot gates; no copied vendor wording. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 numbered revision steps, all prior contract tokens, and all existing `tests/unit/test_skill_contracts.py` assertions. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens (`R9`), keep `TEAMWORK_COMMIT_IDENTITY=role`, and use Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261222-TechnicalWriter-5` in `docs/Team/Decisions.md` freezes the three-architecture triage boundary: deterministic checks stay in `scripts/check_prose.py`, normative specs stay locked under `keep`, and `SKILL.md` stays below `38000` body bytes. |
| 8 | Lanes | `technical-writer T-0009` owns `AC-TW-WR-13`; `developer-1` owns `AC-TW-WR-11` and `AC-TW-WR-14`; `Reviewer-1` and `Reviewer-2` verify and merge locally; CEO closes `AC-TW-WR-15` and syncs both global installed copies. |
| 9 | Unknowns and assumptions | `humanizeai.pro/detector` returned HTTP `403` on passive check and was not probed; its per-sentence perplexity/burstiness design relies strictly on public indexed docs. Pangram architecture cites [DAMAGE](https://arxiv.org/abs/2501.03437) and [Pangram 4 Technical Report](https://arxiv.org/abs/2607.27183) (accessed 2026-12-22). |
| 10 | Evidence plan | Body-byte check (`host_adapters`), `check_prose.py --before/--after` vs `M56` & `M57` backups, `check_prose.py --diff main`, 5-gram clean-room check vs 6 cached HTML pages, `links`, `harness lint`, `harness budget`, `check_release_consistency.py`, `privacy_scan.py`, `mkdocs build --strict`, targeted `pytest`, `preflight`, `selfcheck`, PR, independent Reviewer verdicts, and `cmp -s` across all three skill copies. |

## Brief (M58 - calibrate tw-writing for YouScan <=20% green-band LLM-as-a-judge scoring)

Owner: CEO (intake `P-0012`, Technical Writer deliverable `T-0010`).

### Original prompt (verbatim)

~~~text
/tw update skill tw-writing to bypass https://youscan.io/ai-detector/ with very low ai generation score
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` in clean-room Teamwork prose to add seven holistic LLM-as-a-judge rules targeting YouScan's `<= 20%` green band ([YouScan AI Detector](https://youscan.io/ai-detector/) - accessed 2026-12-22). |
| 2 | User and job | Single-author technical writers and agents publishing web articles need rules that eliminate corporate-we mismatch, copy-edit sterilization, VLM captions, study-guide reference blurbs, textbook variable keys, and unpaced expository runs without harming normative specs or inventing anecdotes. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261222-TechnicalWriter-6` in `docs/Team/Decisions.md`, this M58 brief in `docs/Team/Project.md` (`AC-TW-WR-16`), and contract tests in `tests/unit/test_skill_contracts.py` (`AC-TW-WR-17`). |
| 4 | Acceptance criteria | `AC-TW-WR-16` clean-room `tw-writing` upgrade (`body_bytes < 37500` / `< 38000` cap, `0` lost tokens vs `M56` & `M58` backups, `0` `check_prose --diff main` findings, `0` 5-gram overlaps vs 6 cached public HTML pages, `links` `0`, `harness lint` `0`, `mkdocs --strict` green); `AC-TW-WR-17` contract tests fail-before and pass-after; `AC-TW-WR-18` Reviewer-only local merges, no push, `ledger verify` intact, and byte-equal sync to both global copies. |
| 5 | Non-goals | No push to GitHub `origin`; no edits to `scripts/check_prose.py`, `src/`, or pre-existing `release-engineer T-0004` / `AC-REL-*`; no calling `/api/detect-ai`, scraping past limits, or bypassing auth/gates; no fake typos or copied vendor text. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 revision steps, all prior preservation tokens, and all 95 existing `tests/unit/test_skill_contracts.py` assertions. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens (`R9`), keep `TEAMWORK_COMMIT_IDENTITY=role`, and use Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261222-TechnicalWriter-6` in `docs/Team/Decisions.md` freezes the fourth holistic LLM-as-a-judge layer (`<= 20%` green band) alongside the existing three detector architectures in §7. |
| 8 | Lanes | `technical-writer T-0010` owns `AC-TW-WR-16`; `developer-1` owns `AC-TW-WR-17`; `Reviewer-1` and `Reviewer-2` verify and merge locally; CEO closes `AC-TW-WR-18` and syncs both global copies. |
| 9 | Unknowns and assumptions | Score bands (`max: 20` green, `40` yellow, `70` orange, `100` red) derive from public static frontend `/tmp/youscan_detector_ui.js` `AIDetectorScore` (accessed 2026-12-22). |
| 10 | Evidence plan | Body-byte check (`host_adapters`), `check_prose.py --before/--after` vs `M56` & `M58` backups, `check_prose.py --diff main`, 5-gram clean-room check vs 6 cached HTML pages, `links`, `harness lint`, `harness budget`, `check_release_consistency.py`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `preflight`, `selfcheck`, PR, Reviewer verdicts, and `cmp -s` across all three copies. |

## Brief (M59 - enforce formal scientific publication standard for technical articles in tw-writing)

Owner: CEO (intake `P-0013`, Technical Writer deliverable `T-0011`).

### Original prompt (verbatim)

~~~text
/tw update the skill tw-writing, when it writes technical articles it should always write it like a formal scientific publication/literature/paper
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` so technical articles follow IEEE/ACM-grade formal scientific publication conventions paired with structural cadence discipline, without harming normative specs or informal essays. |
| 2 | User and job | Authors and agents writing bilingual technical articles need formal scholarly register, canonical manuscript structure, defined notation, cited related work, uncertainty bounds, and threats to validity rather than conversational essay tropes. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, superseding ADR `D-20261223-TechnicalWriter` in `docs/Team/Decisions.md`, this M59 brief in `docs/Team/Project.md` (`AC-TW-WR-19`), and contract tests in `tests/unit/test_skill_contracts.py` (`AC-TW-WR-20`). |
| 4 | Acceptance criteria | `AC-TW-WR-19` `SKILL.md` + `Decisions.md` + `Project.md` (`body_bytes < 37500` / `< 38000` cap, `0` lost tokens vs `tw_writing_before_m59.md`, `0` `check_prose --diff main` findings, `links` `0`, `harness lint` `0`, `mkdocs --strict` green); `AC-TW-WR-20` `WRITING_FORMAL_SCIENTIFIC_PUBLICATION_CONCEPTS` fail-before and pass-after (`0` `#` comments, `ruff`/`mypy`/`pytest` green); `AC-TW-WR-21` local Reviewer merges, no push, `ledger verify` intact, and byte-equal sync to both global copies. |
| 5 | Non-goals | No push to GitHub `origin`; no edits to `scripts/check_prose.py`, `src/`, or pre-existing `release-engineer T-0004` / `AC-REL-*`; no invented external URLs in §9; no deletion of accepted `Decisions.md` history. |
| 6 | Constraints and invariants | Preserve all 10 sections of `tw-writing`, all 8 revision steps, all prior preservation tokens, and all existing `tests/unit/test_skill_contracts.py` assertions. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens (`R9`), keep `TEAMWORK_COMMIT_IDENTITY=role`, and use Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261223-TechnicalWriter` in `docs/Team/Decisions.md` freezes the three-way genre split (normative specs, formal scientific technical articles, informal essays/postmortems) and supersedes conversational voice clauses of `M54`-`M58` solely for technical articles. |
| 8 | Lanes | `technical-writer T-0011` owns `AC-TW-WR-19`; `developer T-0014` owns `AC-TW-WR-20`; `Reviewer-1` and `Reviewer-2` verify and merge locally; CEO closes `AC-TW-WR-21` and syncs both global copies. |
| 9 | Unknowns and assumptions | User decisions `A1`/`A2` (2026-12-23) pin hybrid scientific-manuscript standard + structural cadence discipline and authorize downstream Website 18-article rewrite and Firebase deploy. |
| 10 | Evidence plan | Body-byte check (`host_adapters`), `check_prose.py --before/--after`, `check_prose.py --diff main`, `links`, `harness lint`, `check_release_consistency.py --offline`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `preflight`, `selfcheck`, PR, Reviewer verdicts, and `cmp -s` across all three copies. |

## Brief (M60 - integrate clean-room award-paper mechanisms from Best-Paper-Writing-Skill into tw-writing)

Owner: CEO (intake `P-0014`, Technical Writer deliverable `T-0012`).

### Original prompt (verbatim)

~~~text
/tw run deep research on https://github.com/gulucaptain/Best-Paper-Writing-Skill and learn from it, then update tw-writing skill accordingly to write the best paper/publication
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Integrate six clean-room award-paper mechanisms learned from [gulucaptain/Best-Paper-Writing-Skill](https://github.com/gulucaptain/Best-Paper-Writing-Skill)@`f10ba78efb1f9b6c79799acd884e73ef4d4e1145` (`CC BY 4.0`, accessed `2026-12-23`) into `.agents/skills/tw-writing/SKILL.md` without modifying `scripts/check_prose.py`. |
| 2 | User and job | Authors and agents writing scientific manuscripts and technical articles need award-paper routing, claim-to-evidence alignment, causal Method/Experiments flow, takeaway-first captions, and balanced relational prose rhythm. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261223-TechnicalWriter-2` in `docs/Team/Decisions.md`, this M60 brief in `docs/Team/Project.md` (`AC-TW-WR-22`), and contract tests in `tests/unit/test_skill_contracts.py` (`AC-TW-WR-23`). |
| 4 | Acceptance criteria | `AC-TW-WR-22` clean-room `SKILL.md` + docs (`body_bytes < 37500` / `< 38000` cap, `0` lost tokens vs `tw_writing_before_m60.md`, `0` `check_prose --diff main` findings, `0` shared 6-word runs with target ref, `links`/`harness lint`/`mkdocs --strict` green); `AC-TW-WR-23` `WRITING_BEST_PAPER_PUBLICATION_CONCEPTS` fail-before and pass-after (`0` `#` comments, `ruff`/`mypy`/`pytest` green); `AC-TW-WR-24` local Reviewer merges, no push, `tw-learn` §13 intact, `ledger verify` intact, byte-equal global sync. |
| 5 | Non-goals | No bundling of copyrighted `references/exemplars/*` excerpts or CVPR/HTML templates; no edits to `scripts/check_prose.py` (`A2`); no shipped `[TODO]` placeholders; no push to GitHub `origin`; no touch to `ReleaseEngineer T-0004` / `AC-REL-*`. |
| 6 | Constraints and invariants | Preserve all 10 `tw-writing` sections, 8 revision steps, all prior preservation tokens, and all 119 existing `test_skill_contracts.py` tests. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens (`R9`), keep `TEAMWORK_COMMIT_IDENTITY=role`, and use Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261223-TechnicalWriter-2` in `docs/Team/Decisions.md` freezes the six adapted mechanisms inside `tw-writing/SKILL.md` while keeping `scripts/check_prose.py` deterministic and unchanged. |
| 8 | Lanes | `technical-writer T-0012` owns `AC-TW-WR-22`; `developer T-0015` owns `AC-TW-WR-23`; `Reviewer-1` and `Reviewer-2` verify and merge locally; CEO closes `AC-TW-WR-24` and syncs both global copies. |
| 9 | Unknowns and assumptions | User decisions `A1`/`A2` (`2026-12-23`) authorize both `Teamwork` `M60` and downstream 18-article `Website` upgrade + Firebase Hosting deploy. Third-party `references/exemplars/*` files were excluded and never read. |
| 10 | Evidence plan | Body-byte check, `check_prose.py --before/--after`, `check_prose.py --diff main`, 6-gram clean-room overlap check vs `bpws_cleanroom_ref.txt`, `links`, `harness lint`, `check_release_consistency.py --offline`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `preflight`, `selfcheck`, PR, Reviewer verdicts, and `cmp -s` across all 3 copies. |

## Brief (M61 - enforce progressive shallow-to-deep exposition from general baselines to specialized topic solutions in tw-writing)

Owner: CEO (intake P-0015, Technical Writer deliverable T-0013).

### Original prompt (verbatim)

~~~text
/tw 更新技能 tw-writing 让文章呈现为层层递进由浅入深的形式，从通用和常见的概念、手段和方案开始逐渐过渡到文章专题的概念、手段和方案
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/SKILL.md` to enforce failure-driven progressive shallow-to-deep exposition (`general concepts, common methods, and standard baseline solutions -> concrete failure boundaries under real constraints -> topic-specific concepts, formal models, and specialized solutions`) without modifying `scripts/check_prose.py`. |
| 2 | User and job | Authors and agents writing scientific technical articles and long-form engineering essays need an earned conceptual ramp from familiar baselines to specialized models, while short normative specs remain direct and caller-contract-first under `keep`. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, ADR `D-20261223-TechnicalWriter-3` in `docs/Team/Decisions.md`, and this M61 brief in `docs/Team/Project.md` (`AC-TW-WR-25`). |
| 4 | Acceptance criteria | `AC-TW-WR-25` clean-room `SKILL.md` + docs (`body_bytes < 37500` / `< 38000` cap, `0` lost tokens vs `tw_writing_before_m61.md`, `0` `check_prose --diff main` findings, `links`/`harness lint`/`mkdocs --strict` green); `AC-TW-WR-26` contract test coverage proven fail-before and pass-after (`0` `#` comments, `ruff`/`mypy`/`pytest` green); `AC-TW-WR-27` local Reviewer merges, no push, `ledger verify` intact, and clean scratch. |
| 5 | Non-goals | No edits to `scripts/check_prose.py`, `src/`, `tests/`, or `release-engineer T-0004`; no push to GitHub `origin`; no edits to `/home/pingz/Code/Nidvue/Website` or global installed skill copies inside `T-0013`. |
| 6 | Constraints and invariants | Preserve all 10 `tw-writing` sections, 8 revision steps, all prior preservation tokens, and all 120 existing `test_skill_contracts.py` tests. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens (`R9`), keep `TEAMWORK_COMMIT_IDENTITY=role`, and use Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261223-TechnicalWriter-3` in `docs/Team/Decisions.md` freezes the three-regime scope (`Regime (2)` technical articles and `Regime (3)` long-form essays adopt progressive scaffolding; `Regime (1)` short normative specs stay direct under `keep`) and reconciles the ramp with the three-beat funnel intro ban. |
| 8 | Lanes | `technical-writer T-0013` owns `AC-TW-WR-25`; downstream developer lane owns `AC-TW-WR-26`; Reviewer verifies and merges locally; CEO closes `AC-TW-WR-27`. |
| 9 | Unknowns and assumptions | User confirmations `A1`/`A2` (`2026-12-23`) scope progressive exposition to both formal scientific technical articles and long-form essays/architecture walkthroughs/postmortems while keeping short normative specs direct under `keep`. |
| 10 | Evidence plan | Body-byte check (`host_adapters`), `check_prose.py --before/--after`, `check_prose.py --diff main`, `links`, `harness lint`, `harness budget`, `check_release_consistency.py`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `TS-0015`, `preflight`, `selfcheck`, PR, and Reviewer verdict. |

## Brief (M62 - refactor tw-writing under Antigravity 24KB skill-body cap and deploy to Antigravity)

Owner: CEO (intake P-0016, Technical Writer deliverable T-0014).

### Original prompt (verbatim)

~~~text
将技能 tw-writing 更新到 antigravity
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Refactor `.agents/skills/tw-writing/` into Antigravity-compatible progressive disclosure with `SKILL.md` strictly below `24000` body bytes (zero truncation under `agy plugin validate --strict`) while preserving 100% of tokens, contract rules, and `scripts/check_prose.py` unchanged. |
| 2 | User and job | Antigravity sessions loading `tw-writing` need the full core workflow, three-regime split, and `M61` progressive shallow-to-deep rules inside `24000` body bytes, with on-demand Regime (2) manuscript craft and detector/evidence references. |
| 3 | Deliverables | Split `.agents/skills/tw-writing/SKILL.md`, `.agents/skills/tw-writing/references/scientific-manuscripts.md`, and `.agents/skills/tw-writing/references/detectors-and-evidence.md`, plus ADR `D-20261223-TechnicalWriter-4` in `docs/Team/Decisions.md` and this `M62` brief in `docs/Team/Project.md` (`AC-TW-WR-29`). |
| 4 | Acceptance criteria | `AC-TW-WR-28` loader/harness support ready prior to split; `AC-TW-WR-29` `SKILL.md` `body_bytes < 24000`, `0` lost tokens vs `tw_writing_before_m62.md`, `0` `check_prose --diff main` findings, portable `references/*.md`, and `links`/`harness lint`/`harness budget`/`check_release_consistency`/`privacy_scan`/`mkdocs --strict`/`pytest` green; `AC-TW-WR-30` Reviewer-merged local state deployed cleanly to Antigravity with zero truncation warnings. |
| 5 | Non-goals | No edits to `src/`, `tests/`, `scripts/check_prose.py`, `release-engineer T-0004`, `/home/pingz/Code/Nidvue/Website`, or global skill copies inside `T-0014`; no push to GitHub `origin`; no self-merge. |
| 6 | Constraints and invariants | Keep all 10 `tw-writing` headings, all 8 revision steps, all `test_the_writing_skill_preserves_contracts_and_guards_session_leakage` assertions, `VERDICT_RE` directly on `SKILL.md`, all `M61` progressive-depth rules, and `0` lost preservation tokens across the combined 3-file corpus. Emit zero unmarked release tokens, keep `TEAMWORK_COMMIT_IDENTITY=role`, and wrap verbatim prompts in tilde fences. |
| 7 | Interfaces to freeze | `D-20261223-TechnicalWriter-4` in `docs/Team/Decisions.md` freezes the three-file progressive-disclosure layout (`SKILL.md` + `references/scientific-manuscripts.md` + `references/detectors-and-evidence.md`) and portable relative links (`../SKILL.md` only, no `../../../../AGENTS.md`). |
| 8 | Lanes | `technical-writer T-0014` owns `AC-TW-WR-29` (Wave 2); Reviewer verifies and merges locally; CEO/deployment lane closes `AC-TW-WR-30`. |
| 9 | Unknowns and assumptions | Antigravity's `24000`-byte body cap excludes YAML frontmatter; targeting `19500-22500` body bytes leaves headroom for minor maintenance while keeping all core rules always loaded. |
| 10 | Evidence plan | `_parse_frontmatter` byte checks on all 3 skill files, `check_prose.py --before/--after`, `check_prose.py --diff main`, `links`, `harness lint`, `harness budget`, `check_release_consistency.py`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `TS-0015`, `preflight`, `selfcheck`, PR, and Reviewer verdict. |

## Brief (M63 - upgrade tw-writing to accessible plain-language shallow-to-deep explainers)

Owner: CEO (intake P-0017, Technical Writer deliverable T-0015).

### Original prompt (verbatim)

~~~text
/tw 更新技能 tw-writing 让文章呈现为层层递进由浅入深的形式，从通用和常见的概念、手段和方案开始逐渐过渡到文章专题的概念、手段和方案，同时文章需要通俗易懂即使没有很强的专业背景和知识经验也能容易看懂和理解
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/` so general technical articles default to accessible plain-language shallow-to-deep explainers (`通俗深度技术科普/导读体`) that readers without strong specialist background can understand in one read, while keeping `references/scientific-manuscripts.md` opt-in for explicit formal scientific papers, short normative specs neutral under `keep`, and `SKILL.md` below `24000` body bytes. |
| 2 | User and job | General technical readers and non-specialists reading articles, explainers, essays, walkthroughs, and postmortems need plain intuition, familiar baselines, and walked micro-examples before specialist jargon or formal equations. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, `.agents/skills/tw-writing/references/scientific-manuscripts.md`, and `.agents/skills/tw-writing/references/detectors-and-evidence.md`, plus ADR `D-20261223-TechnicalWriter-5` in `docs/Team/Decisions.md` and this `M63` brief in `docs/Team/Project.md` (`AC-TW-WR-31`). |
| 4 | Acceptance criteria | `AC-TW-WR-31` encodes the three-regime re-balance, zero-prerequisite reader baseline, relatable everyday entry, plain intuition before jargon, walked micro-examples alongside equations, plain question- or problem-driven headings and captions, conversational active prose on explainers, Step 3/4 accessibility audits, and §6 non-specialist retell gate with `body_bytes < 24000` and `0` lost tokens; `AC-TW-WR-32` updates contract tests pinning the new accessible-explainer regime; `AC-TW-WR-33` verifies Reviewer-only local merges and downstream deployment parity. |
| 5 | Non-goals | No edits to `src/`, `tests/`, `scripts/check_prose.py`, `release-engineer T-0004`, `/home/pingz/Code/Nidvue/Website`, or global skill copies inside `T-0015`; no push to GitHub `origin`; no self-merge. |
| 6 | Constraints and invariants | Preserve all 10 `tw-writing` headings, all 8 revision steps, `verdict: no observed effect`, both `references/*.md` links, `test_the_writing_skill_preserves_contracts_and_guards_session_leakage`, `WRITING_PROGRESSIVE_DEPTH_CONCEPTS[:9]`, all prior preservation tokens across the 3-file corpus, and `SKILL.md` `body_bytes < 24000`. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens, and commit with `TEAMWORK_COMMIT_IDENTITY=role`. |
| 7 | Interfaces to freeze | `D-20261223-TechnicalWriter-5` in `docs/Team/Decisions.md` supersedes `D-20261223-TechnicalWriter` for general technical articles while freezing `references/scientific-manuscripts.md` as opt-in for explicit Regime (3) formal scientific papers. |
| 8 | Lanes | `technical-writer T-0015` owns `AC-TW-WR-31` (Wave 2); downstream test/contract lane owns `AC-TW-WR-32`; Reviewer verifies and merges locally; CEO/deployment lane closes `AC-TW-WR-33`. |
| 9 | Unknowns and assumptions | Target `21500-23500` body bytes in `SKILL.md` leaves headroom below Antigravity's `24000`-byte cap while keeping all core explainer rules always loaded. |
| 10 | Evidence plan | `_parse_frontmatter` byte checks on all 3 skill files, `check_prose.py --before/--after`, `check_prose.py --diff main`, `links`, `harness lint`, `harness budget`, `check_release_consistency.py --offline`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `TS-0015`, `preflight`, `selfcheck`, PR, and Reviewer verdict. |

## Brief (M64 - upgrade tw-writing to accessible yet scientifically rigorous shallow-to-deep explainers)

Owner: CEO (intake P-0018, Technical Writer deliverable T-0016).

### Original prompt (verbatim)

~~~text
/tw 更新技能 tw-writing 让文章呈现为层层递进由浅入深的形式，从通用和常见的概念、手段和方案开始逐渐过渡到文章专题的概念、手段和方案，同时文章需要通俗易懂即使没有很强的专业背景和知识经验也能容易看懂和理解，同时文章依旧科学严谨
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Upgrade `.agents/skills/tw-writing/` so Regime (2) technical articles and explainers pair zero-prerequisite shallow-to-deep readability with full scientific rigor (`accessible yet scientifically rigorous`), keeping `references/scientific-manuscripts.md` opt-in for explicit Regime (3) formal scientific papers, Regime (1) short normative specs neutral under `keep`, and `SKILL.md` strictly below `24000` body bytes. |
| 2 | User and job | Non-specialist readers and domain skeptics reading deep technical explainers need everyday intuition, familiar baselines, and walked numerical examples alongside formal definitions, boundary conditions, calibrated claim verbs, experimental limits, and dignified tone. |
| 3 | Deliverables | Updated `.agents/skills/tw-writing/SKILL.md`, `.agents/skills/tw-writing/references/detectors-and-evidence.md`, and `.agents/skills/tw-writing/references/scientific-manuscripts.md`, plus ADR `D-20261223-TechnicalWriter-6` in `docs/Team/Decisions.md` and this `M64` brief in `docs/Team/Project.md` (`AC-TW-WR-34`). |
| 4 | Acceptance criteria | `AC-TW-WR-34` encodes the ten frozen M64 rigor rules (accessible-yet-rigorous Regime (2), analogy-to-formalism handoff, complete math/boundary specs with numerical micro-examples, calibrated epistemic verbs and substantiated qualifiers, fair baseline attribution, explicit experimental design/confounders/threats to validity, dignified plain-language register without slang or exclamation marks, four-beat paragraph chain and outline rigor audit, dual non-specialist + domain-skeptic Read gate, and `D-20261223-TechnicalWriter-6` falsifier pointer) with `body_bytes < 24000` and `0` lost tokens; `AC-TW-WR-35` pins M64 contract tests; `AC-TW-WR-36` verifies Reviewer-only local merges and downstream deployment parity. |
| 5 | Non-goals | No edits to `src/`, `tests/`, `scripts/check_prose.py`, `release-engineer T-0004`, the sibling `Website` repo, or global skill copies inside `T-0016`; no push to GitHub `origin`; no self-merge. |
| 6 | Constraints and invariants | Preserve all 10 `tw-writing` headings, all 8 revision steps, `verdict: no observed effect`, both `references/*.md` links, `test_the_writing_skill_preserves_contracts_and_guards_session_leakage`, `WRITING_PROGRESSIVE_DEPTH_CONCEPTS[:9]`, `WRITING_ACCESSIBLE_EXPLAINER_CONCEPTS[:9]`, all prior preservation tokens across the 3-file corpus, and `SKILL.md` `body_bytes < 24000`. Wrap verbatim prompts in tilde fences, emit zero unmarked release tokens, and commit with `TEAMWORK_COMMIT_IDENTITY=role`. |
| 7 | Interfaces to freeze | `D-20261223-TechnicalWriter-6` in `docs/Team/Decisions.md` refines `D-20261223-TechnicalWriter-5` for scientific rigor, evidence calibration, boundary specs, dignified register, and dual Read gates while keeping `references/scientific-manuscripts.md` opt-in for Regime (3). |
| 8 | Lanes | `technical-writer T-0016` owns `AC-TW-WR-34` (Wave 1); downstream test/contract lane owns `AC-TW-WR-35`; Reviewer verifies and merges locally; CEO/deployment lane closes `AC-TW-WR-36`. |
| 9 | Unknowns and assumptions | Target `23300-23850` body bytes in `SKILL.md` keeps headroom below Antigravity's `24000`-byte cap while keeping all ten M64 rules always loaded. |
| 10 | Evidence plan | `_parse_frontmatter` byte checks on all 3 skill files, `check_prose.py --before/--after`, `check_prose.py --diff main`, `links`, `harness lint`, `harness budget`, `check_release_consistency.py --offline`, `privacy_scan.py`, `mkdocs build --strict`, `pytest`, `TS-0015`, `preflight`, `selfcheck`, PR, and Reviewer verdict. |

## Brief (M65 - publish release 1.9.2 and synchronize remotes)

Owner: CEO (intake `P-0019`, Technical Writer deliverable `T-0017`).

### Original prompt (verbatim)

~~~text
/tw push and release
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Publish release `1.9.2` to GitHub, Release assets, npm, GHCR, and Docs from a verified, CI-green `main` revision, then open the `1.9.3` development cycle and synchronize remotes. |
| 2 | User and job | The owner asks to push accumulated changes (`M53`-`M64`) and ship release `1.9.2`; good = complete release notes, green CI and online `R1..R10` gates, published artifacts across every channel, and clean post-release state. |
| 3 | Deliverables | Updated `CHANGELOG.md` (`[1.9.2] - 2026-12-23`), `CITATION.cff` (`1.9.2`, `2026-12-23`), this `M65` brief in `docs/Team/Project.md`, refreshed `AuditManifest.json`/`.md`, PR `release/1.9.2`, annotated tag `1.9.2`, published Release/npm/GHCR/Docs artifacts, and post-tag `1.9.3` bump. |
| 4 | Acceptance criteria | `AC-REL-9` single `[1.9.2]` changelog section covering changes since `v1.9.1`, reviewed, merged, and pushed to `main` with CI green; `AC-REL-10` annotated tag `1.9.2` pushed on the CI-green head with Release, GHCR, Docs, and npm `@nidvue/teamwork@1.9.2` published and online `R1..R10` at `0` problems. |
| 5 | Non-goals | No PyPI publish, no history rewrite, no force-push, no moving or deleting published tags, no edits to `src/`, `tests/`, or `scripts/`, and no gate weakening. |
| 6 | Constraints and invariants | CEO tags; only Release Engineer pushes; npm publishes via CI OIDC; `TEAMWORK_COMMIT_IDENTITY=role`; Reviewer-only merges; zero bare untagged `1.9.2` version tags (`R9`); zero credentials read or stored. |
| 7 | Interfaces to freeze | `src/teamwork/version.py` remains the single version source; `R1..R10` in `scripts/check_release_consistency.py` defines release parity; existing changelog bullets stay verbatim. |
| 8 | Lanes | `TechnicalWriter T-0017` owns `CHANGELOG.md`, `CITATION.cff`, and this `M65` brief (`AC-REL-9`); `ReleaseEngineer` owns `AuditManifest`, PR `release/1.9.2`, and pushes; `Reviewer` verifies and merges; `CEO` cuts tag `1.9.2` and closes `AC-REL-10`. |
| 9 | Unknowns and assumptions | User authorizations `A1`/`A2` (2026-12-23) authorize releasing Teamwork `1.9.2` across GitHub/Release/npm/GHCR/Docs, pushing Website `main`, opening the `1.9.3` development cycle, and refreshing `AuditManifest`. |
| 10 | Evidence plan | `check_prose.py --before/--after` and `--diff main`, `check_release_consistency.py --offline`, `links`, `privacy_scan.py --tree`, targeted `pytest`, `mkdocs build --strict`, `preflight`, `selfcheck`, PR, Reviewer verdict, CI/Docs/CodeQL checks, and post-tag online `R1..R10`. |

## Brief (M66 - route CI macOS matrix cell to macos-26-intel to eliminate arm64 queue-timeout cancellations)

Owner: CEO (intake `P-0020`, Release Engineer deliverable `T-0005`).

### Original prompt (verbatim)

~~~text
/tw fix CI errors
~~~

### Rewritten brief

| # | Part | Content |
|---|---|---|
| 1 | Objective | Eliminate 15-minute `macos-latest` arm64 runner-acquisition cancellations by routing the CI macOS matrix cell to `macos-26-intel` while keeping the required status check context `"test (macos-latest / py3.13)"` unchanged. |
| 2 | User and job | CI hits recurring `infra-runner` cancellations on `macos-latest` (4 runs / 3 episodes per `scripts/ci_history.py`, including run `51450794990` job `158991643839`); good = reliable macOS runner acquisition with branch protection and contract tests intact. |
| 3 | Deliverables | Updated `.github/workflows/ci.yml` (`runs-on: ${{ matrix.runner || matrix.os }}` and `runner: macos-26-intel`), ADR `D-20261223-ReleaseEngineer` in `docs/Team/Decisions.md`, and this `M66` brief in `docs/Team/Project.md`. |
| 4 | Acceptance criteria | `AC-CI-RUNNER-1` workflow routes macOS cell to `macos-26-intel`, keeps `os: macos-latest`, job `name`, and `paths` unchanged, and passes all local contract and doc gates; `AC-CI-RUNNER-2` pushed commit runs the macOS cell on a `macos-26-intel` hosted runner without acquisition timeout; `AC-CI-RUNNER-3` required status check `"test (macos-latest / py3.13)"` reports green on GitHub. |
| 5 | Non-goals | No edits to `Architecture.md`, `pyproject.toml`, test files, or scripts; no renaming of required status checks or artifact names; no changes to Linux or Windows matrix cells; no force-push or history rewrite. |
| 6 | Constraints and invariants | Closed-lane `.github/workflows/ci.yml` authorized by CEO (`Q-0008` Option 1); keep the exact `# macOS runs` anchor right after `ubuntu-latest` `"3.13"` `xdist`; zero bare SemVer tokens (`R9`); `TEAMWORK_COMMIT_IDENTITY=role`; Reviewer-only merges. |
| 7 | Interfaces to freeze | `D-20261223-ReleaseEngineer` in `docs/Team/Decisions.md` freezes `runs-on: ${{ matrix.runner || matrix.os }}` with `runner: macos-26-intel` as the macOS pool routing rule while `os: macos-latest` remains the matrix label. |
| 8 | Lanes | `ReleaseEngineer T-0005` owns `.github/workflows/ci.yml`, ADR, and this brief (`AC-CI-RUNNER-1`); `Reviewer` verifies and merges locally; post-merge push and CI verification close `AC-CI-RUNNER-2` and `AC-CI-RUNNER-3`. |
| 9 | Unknowns and assumptions | GitHub's `macos-26-intel` pool (4-vCPU / 14 GB x64 per [GitHub Actions runner-images README](https://github.com/actions/runner-images/blob/main/README.md) - accessed 2026-12-23) has sufficient capacity to avoid the arm64 acquisition timeouts observed in `CI` run `51450794990`. |
| 10 | Evidence plan | `check_prose.py --before/--after` and `--diff main`, targeted CI contract `pytest`, `check_release_consistency.py --offline --head-is-default-branch=no`, `links`, `privacy_scan.py --tree`, `mkdocs build --strict`, `TS-` release record, `preflight`, `selfcheck`, PR, and Reviewer verdict. |
