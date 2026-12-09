# CI reliability report

Owner: Architect

Related: Architecture 27.10 · Decisions, ADR `D-20261209-Architect-2` · Release.

## Scope and method

This is the M50 reliability deliverable: the measured CI failure rate, the
classified failure classes and their root causes, the fixes that landed in the
milestone, and the backlog that did not. It covers the GitHub Actions history of
`Nidvue/Teamwork` over the window printed in section 1, ingested by
`scripts/ci_history.py` from the frozen fixture `tests/fixtures/ci_history`.

The fixture is the deterministic artifact the `system` layer certifies: standard
library only, no network, byte-identical across runs. Sections 1 to 9 below are the
tool's Markdown output verbatim. No number in them is typed by hand. A live refresh
is a separate command; the measured baseline below comes from the CEO intake, and
the tool's own live refresh is still UNVERIFIED (see Limitations).

The taxonomy, JSON schema and report sections are frozen in Architecture 27.10
and ADR `D-20261209-Architect-2` in Decisions.

The eight runs that proved each class at intake are linked here; they are the
worked cases of the frozen taxonomy, not rows of the fixture.

| class | evidence run |
|---|---|
| identity-bot | [47892448363](https://github.com/Nidvue/Teamwork/actions/runs/47892448363) |
| identity-committer | [47697931263](https://github.com/Nidvue/Teamwork/actions/runs/47697931263) |
| release-drift | [48156942490](https://github.com/Nidvue/Teamwork/actions/runs/48156942490) |
| platform | [47534091905](https://github.com/Nidvue/Teamwork/actions/runs/47534091905) |
| dependency-cve | [48287925353](https://github.com/Nidvue/Teamwork/actions/runs/48287925353) |
| docs-contract | [47920242385](https://github.com/Nidvue/Teamwork/actions/runs/47920242385) |
| privacy | [47891710884](https://github.com/Nidvue/Teamwork/actions/runs/47891710884) |
| infra-runner | [48167233351](https://github.com/Nidvue/Teamwork/actions/runs/48167233351) |

Sources accessed 2026-12-09.

```sh
.venv/bin/python scripts/ci_history.py --input dir --dir tests/fixtures/ci_history \
    --now 2026-12-09T00:00:00Z --json dist/ci-history.json --md dist/ci-history.md
```

`make ci-history` runs the same script with `--input gh` for a live snapshot; it
needs an authenticated `gh` and a window, and it fetches each failed job's log.

## 1. Window and coverage

- window: 2026-11-02T10:00:00Z to 2026-12-08T10:00:00Z
- runs: 17
- failed runs: 16
- failed jobs: 17
- incomplete jobs: 1 (UNVERIFIED)
- tags: 2
- commits: 40
- source: dir Nidvue/Teamwork

## 2. Failure rate by month

| month | runs | failed | failure rate |
|---|---|---|---|
| 2026-11 | 10 | 10 | 100.0% |
| 2026-12 | 7 | 6 | 85.7% |

## 3. Failure rate by workflow and job

| workflow | runs | failed | failure rate |
|---|---|---|---|
| CI | 16 | 15 | 93.8% |
| Docs | 1 | 1 | 100.0% |

| workflow | job | executions | failed | failure rate |
|---|---|---|---|---|
| CI | test (ubuntu-latest / py3.13) | 4 | 4 | 100.0% |
| CI | container (build, lint, scan, compose smoke) | 2 | 2 | 100.0% |
| CI | docs contract (tests that read the prose) | 2 | 2 | 100.0% |
| CI | test (macos-latest / py3.13) | 2 | 2 | 100.0% |
| CI | test (ubuntu-latest / py3.12) | 3 | 2 | 66.7% |
| CI | committer guard (no account stamped into main) | 1 | 1 | 100.0% |
| CI | lint and types | 1 | 1 | 100.0% |
| CI | test (ubuntu-latest / py3.11) | 1 | 1 | 100.0% |
| CI | test (windows-latest / py3.13 / unit-s-z) | 1 | 1 | 100.0% |
| Docs | links + privacy + strict build | 1 | 1 | 100.0% |

| workflow | job | executions | failed | failure rate |
|---|---|---|---|---|
| CI | committer guard (no account stamped into main) | 1 | 1 | 100.0% |
| CI | container (build, lint, scan, compose smoke) | 2 | 2 | 100.0% |
| CI | docs contract (tests that read the prose) | 2 | 2 | 100.0% |
| CI | lint and types | 1 | 1 | 100.0% |
| CI | test (macos-latest / py3.13) | 2 | 2 | 100.0% |
| CI | test (ubuntu-latest / py3.11) | 1 | 1 | 100.0% |
| CI | test (ubuntu-latest / py3.12) | 3 | 2 | 66.7% |
| CI | test (ubuntu-latest / py3.13) | 4 | 4 | 100.0% |
| CI | test (windows-latest / py3.13 / unit-s-z) | 1 | 1 | 100.0% |
| Docs | links + privacy + strict build | 1 | 1 | 100.0% |

## 4. Classes

| class | failures | runs | first seen | last seen | recurrence weeks | examples |
|---|---|---|---|---|---|---|
| infra-runner | 1 | 1 | 2026-11-23T10:00:00Z | 2026-11-23T10:00:00Z | 1 | 1008 |
| config | 2 | 2 | 2026-11-08T10:00:00Z | 2026-11-26T10:00:00Z | 2 | 1003, 1009 |
| dependency-cve | 2 | 2 | 2026-11-14T10:00:00Z | 2026-12-08T10:00:00Z | 2 | 1005, 1017 |
| release-drift | 0 | 0 | n/a | n/a | 0 |  |
| identity-bot | 1 | 1 | 2026-11-02T10:00:00Z | 2026-11-02T10:00:00Z | 1 | 1001 |
| identity-committer | 1 | 1 | 2026-11-05T10:00:00Z | 2026-11-05T10:00:00Z | 1 | 1002 |
| privacy | 1 | 1 | 2026-11-20T10:00:00Z | 2026-11-20T10:00:00Z | 1 | 1007 |
| docs-contract | 2 | 2 | 2026-11-17T10:00:00Z | 2026-12-08T10:00:00Z | 2 | 1006, 1017 |
| platform | 1 | 1 | 2026-11-11T10:00:00Z | 2026-11-11T10:00:00Z | 1 | 1004 |
| flaky-test | 2 | 2 | 2026-11-29T10:00:00Z | 2026-12-07T10:00:00Z | 2 | 1010, 1016 |
| code-defect | 2 | 2 | 2026-12-03T10:00:00Z | 2026-12-04T10:00:00Z | 1 | 1012, 1013 |
| unknown | 2 | 2 | 2026-12-05T10:00:00Z | 2026-12-06T10:00:00Z | 1 | 1014, 1015 |

## 5. Recurrence and MTTR

| class | episodes | open / closed | median closed hours | longest closed hours | open age hours | recurrences | failures covered |
|---|---|---|---|---|---|---|---|
| infra-runner | 1 | 0 / 1 | 192.0 | 192.0 | n/a | 0 | 1 |
| config | 1 | 0 / 1 | 552.0 | 552.0 | n/a | 0 | 2 |
| dependency-cve | 2 | 1 / 1 | 408.0 | 408.0 | 14.0 | 1 | 2 |
| identity-bot | 1 | 0 / 1 | 696.0 | 696.0 | n/a | 0 | 1 |
| identity-committer | 1 | 0 / 1 | 624.0 | 624.0 | n/a | 0 | 1 |
| privacy | 1 | 1 / 0 | n/a | n/a | 446.0 | 0 | 1 |
| docs-contract | 2 | 1 / 1 | 336.0 | 336.0 | 14.0 | 1 | 2 |
| platform | 1 | 0 / 1 | 480.0 | 480.0 | n/a | 0 | 1 |
| flaky-test | 2 | 1 / 1 | 48.0 | 48.0 | 38.0 | 1 | 2 |
| code-defect | 1 | 1 / 0 | n/a | n/a | 134.0 | 0 | 2 |
| unknown | 1 | 1 / 0 | n/a | n/a | 86.0 | 0 | 2 |

## 6. Release outcomes

| tag | version | release | ghcr conclusion | image digest |
|---|---|---|---|---|
| v1.0.0 | 1.0.0 | ok | success | sha256:aaa |
| v1.0.1 | 1.0.1 | missing | n/a | n/a |

## 7. Commit fix history

| kind | scope | count |
|---|---|---|
| fix | release | 6 |
| revert | ci | 6 |
| test | identity | 6 |

| identity | domain | count |
|---|---|---|
| author | agents.nidvue.com | 38 |
| author | example.com | 1 |
| author | users.noreply.github.com | 1 |
| committer | agents.nidvue.com | 38 |
| committer | example.com | 1 |
| committer | github.com | 1 |

## 8. Backlog

| class | open | owner | next action |
|---|---|---|---|
| code-defect | 2 | developer | fix the code under test |
| unknown | 2 | architect | add a signature rule or attach the missing log |
| dependency-cve | 1 | release-engineer | bump the base image or pinned dependency |
| docs-contract | 1 | technical-writer | restore the prose layout contract |
| flaky-test | 1 | tester | isolate the test or its timing |
| privacy | 1 | release-engineer | redact the offending value and fix its source |

## 9. Gaps

| run | job | reason |
|---|---|---|
| 1014 | test (ubuntu-latest / py3.13) | log unavailable: fixture log missing |
| 1015 | test (ubuntu-latest / py3.13) | something odd happened and no rule names it |

## Measured live baseline (2026-11..12, 300 runs)

This section is the CEO intake measurement of 2026-12-09, not the fixture and not
`scripts/ci_history.py` output. The live ingest did not finish inside the intake
budget (`D-20261209-CEO-8`), so the counts below come from `gh run list` and
`gh run view --json jobs` over the 300 runs created since 2026-11-01. Sections 1 to
9 above are the deterministic fixture and are unchanged.

| month | runs | failed | failure rate |
|---|---|---|---|
| 2026-11 | 54 | 5 | 9.3% |
| 2026-12 | 246 | 54 | 22.0% |

| workflow | runs | failed | failure rate |
|---|---|---|---|
| CI | 99 | 47 | 47.5% |
| Docs | 93 | 9 | 9.7% |
| ghcr | 3 | 2 | 66.7% |
| Release | 3 | 1 | 33.3% |
| CodeQL | 79 | 0 | 0.0% |

277 of the 300 runs sit in these five workflows. 59 runs failed in total and 20 of
the 59 came from Dependabot branches. At job level those runs carry 237 matrix cell
failures across 47 CI runs, then container 14, docs links+privacy 9, privacy 8,
committer guard 6, lint 6, npm 1 and GitHub Release 1.

Top classes, in the order the intake ranked them. The eight runs already linked at
the top of this report are the worked case for each class; the extra platform runs
are the variants that share the class.

| class | evidence | measured signature |
|---|---|---|
| identity-bot, identity-committer | 20 of 59 failing runs | Dependabot branch rejected by the identity guard; personal committers also rejected (47892448363, 47769147239, 47697931263) |
| privacy | 8 job failures | personal-email committers in history, 16 findings in 47891710884 |
| release-drift | 1 run | AC-20/AC-21 claimed green while the run exits `[1, 0]` (48156942490) |
| platform | 5 runs | fcntl missing on Windows (47534091905), UTF-8 reader without encoding (47648052647), bounded reads (47665748624, 47658403742, 47657230097) |
| docs-contract | 9 Docs job failures | README layout and cap (47920242385) |
| dependency-cve | 1 run | Trivy CVE (48287925353) |
| infra-runner | 1 run | macOS arm64 runner starvation (48167233351) |
| config, external drift | 2 runs | ghcr uppercase image (48167275537), npm propagation (48150281372) |

Reproduce the counts:

```sh
gh run list --created '>=2026-11-01' --limit 300 \
    --json databaseId,workflowName,conclusion,headBranch,createdAt
gh run view <run-id> --json jobs
```

## Milestone fixes

Each class below has a fix task and its state read from the task board at this
revision. A class with no row sits in the backlog, where section 8 names its owner
and next action.

| class | fix | task | state |
|---|---|---|---|
| identity-bot, identity-committer | accept role mailboxes and host bots in the identity guard | developer T-0004 | done, merged 13c4b098 |
| platform | sandbox, UTF-8 and bounded-read gates | developer T-0005 | done, merged fcc54340 |
| privacy | redact personal committer emails and fix the source | release-engineer T-0003 | done, merged 456ad9db |
| release-drift | eliminate tag/version drift | release-engineer T-0012 | doing, P-0013 open |
| ci-history tool and report | audit tool, schema, closed episodes | developer T-0003 | done, merged 9f69b9a2 |

## Limitations and UNVERIFIED

- Sections 1 to 9 are a snapshot of the frozen fixture. The measured live baseline is
  a separate intake measurement, hand-recorded from `gh` and not tool output. A
  completed `--input gh` run replaces both with one deterministic measurement; it
  did not finish inside the intake budget (`D-20261209-CEO-8`).
- Jobs whose log could not be fetched are counted in `window.incomplete_jobs` and
  listed in section 9 as `class: unknown`. An empty error log is not evidence that
  a class is safe.
- `window.failed_runs` counts runs with at least one failure record;
  `window.failed_jobs` counts records, so a matrix run contributes one per cell.
- MTTR and recurrence follow the episode definition of
  Architecture 27.10: an open episode reports its age at
  `--now`, never a substitute close time.
- The commit fix history in section 7 is descriptive. It groups `fix`, `test` and
  `revert` subjects by `(kind, scope)` and makes no causal claim.

## Reproduce

Run the fixture command above at the merged revision of this file. The tool exits 0
on a produced document and 2 only on an ingest or schema error; finding failures is
not an error.
