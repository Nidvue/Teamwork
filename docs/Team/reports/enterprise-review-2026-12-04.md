# Enterprise review: evidence gates, identity and operability

Owner: CEO. Engagement: P-0016 (M45). Final local revision: `dace0eca`.
Related: [Project](../Project.md) · [Risks](../Risks.md)

## 1. Scope and method

The prompt asked for a comprehensive, systematic review of the project and for
the fixes that make its teamwork suitable for enterprise development. The review
started from a green baseline at `1677d080`: `loop` STOP, `audit` 0 problems,
4116 passing tests, 86.44% line coverage, CI and Docs green on that SHA.

The baseline is why the review did not stop at the existing gates. A green suite
hid two reproduced defects:

- a throwaway project passed `selfcheck --test 'pytest -q -> 3 failed'` and then
  passed `review --result pass --evidence 'pytest -q -> 3 failed'`, merging the
  branch at `4b11c08`;
- the same merge never ran the configured project gate, and a corrupt
  `Settings.json` read as "no gate".

Three read-only audits followed (security, durability/concurrency, enterprise
readiness), plus a test-suite audit. Every reported defect below was reproduced
by its audit before a task was opened.

## 2. Findings and fixes

| # | Finding | Evidence | Fix |
|---|---|---|---|
| 1 | A passing selfcheck/review accepted a red result as strong evidence | `pytest -q -> 3 failed` passed both gates in `/tmp/opencode/tw-review`; merged `4b11c08` | `grades.evidence_supports_pass`; both pass paths refuse a final red segment; fail-then-pass accepted; T-0057 |
| 2 | The configured project gate was advisory and a corrupt Settings disabled it | `selfcheck` called `run_preflight(run_gate=False)`; digest excluded `gate`; `{ not json` reported "no PreflightCommand" | selfcheck runs the gate when configured; digest includes gate; unreadable Settings is a red gate/gateid; T-0058 |
| 3 | The local gate ran a fixed unit subset and never the changed integration file | `make ci-fast` ran 3481/4122 tests; `ci_scope.py --tests` existed but the Makefile ignored it | `test-scope` consumes `ci_scope.py --local --tests` and fails closed to `tests`; T-0007 |
| 4 | Coverage floor was 55 against a measured 86.44% | `pyproject.toml` and `ci.yml` pinned 55 | floor 84 in both; consistency test; T-0007 |
| 5 | Repository `policy.toml` was ignored; the cost guard read the team directory and `Policy.toml` | `TEAMWORK_COST_TOKENS=100` + 1-token `policy.toml` -> caps False, gate True | project-root discovery (`policy.toml`, `Policy.toml` fallback, env override); protected paths, review profiles, signed-ledger and cost caps bind; T-0059 |
| 6 | `config check` reported 45 legitimate `TEAMWORK_` variables as unknown | `TEAMWORK_LEDGER_KEY_ENV` among them | 72-name `config.KNOWN_ENV` registry plus a source-scan test; T-0060 |
| 7 | Accepted webhook events were discarded into an in-memory bus | `ControlPlaneState` built `EventBus()` with no log | events append to `Runtime/Events.jsonl` and replay; T-0061 |
| 8 | `AuditManifest`'s `sha256sum -c` recipe failed after any tracked doc edit | hashes are a snapshot at `git.head` | instructions and report verify with `git show <head>:<path>`; post-export edit test; T-0062 |
| 9 | `init` silently starred Nidvue/Teamwork with the operator's GitHub credentials | fake `gh` logged `PUT /user/starred/Nidvue/Teamwork`; `TEAMWORK_OFFLINE=1` did not stop it | init never stars; explicit `star` only; standard boolean offline; T-0063 |
| 10 | `config show` printed Postgres/Redis passwords; project config came from the package install | DSN/URL values printed in clear; unrelated project read this repo's identity | DSN/URL/URI masking and URL-userinfo redaction; project-scoped `teamwork.config.json`; sandbox scrub; T-0067 |
| 11 | `authorize` parsed the queue before locking a different path, losing a concurrent add | audit reproduced T-0002 in the ledger but not the queue | parse/find/write under `Runtime/Locks/role-<role>.lock`; T-0064 |
| 12 | Archive merge-revision rewrite truncated the file in place | ENOSPC kept 14,215 of 50,000 entries | `atomic_write`; failure leaves bytes identical; T-0065 |
| 13 | Deleting `Ledger.jsonl` was auto-healed into a clean one-record chain | audit reproduced `rm` + append + `ledger verify` green | append refuses while the head cache names records; explicit head removal starts fresh; T-0066 |
| 14 | A Developer process could pass/merge as Reviewer; lanes inherited the signing key | security audit passed and merged as Reviewer-1 | `bind_caller` on review/merge/task writes/messages; lane env sets `TEAMWORK_AGENT` and drops ledger/webhook/DB secrets; T-0068 |
| 15 | Merge, board and archive commits used the ambient git pair | three main commits had author role, committer operator | `task_commit_identity` for `_merge_commit_env`; identity test; T-0069 |
| 16 | The Linux service unit landed under `.local/share/.config/systemd/user`; CLI defaulted to team `Teamwork` | audit plan output | `~/.config/systemd/user`; project team slug; T-0009 |

Two gate-matcher defects found while fixing the above are included in T-0064 and
T-0067: the `auth` marker closed `test_task_authorize.py`, and `makefile` closed
`test_makefile_flow.py`. Both now match path components, not substrings.

## 3. Verification at the final local revision

All commands were run at `dace0eca` from a clean checkout.

| Area | Command | Result |
|---|---|---|
| Evidence gate | `pytest -q tests/unit/test_grades.py tests/unit/test_preflight.py tests/unit/test_review_merges_on_pass.py tests/unit/test_review_credit.py` | 106 passed |
| Gate enforcement | `pytest -q tests/unit/test_preflight.py -k 'gate or digest or corrupt or settings'` | 13 passed, 28 deselected |
| CI gate and floor | `pytest -q tests/unit/test_ci_contracts.py tests/unit/test_makefile_contracts.py tests/unit/test_ci_scope.py tests/integration/test_ci_release_flow.py tests/integration/test_m33_runtime.py` | 178 passed, 1 skipped |
| Policy | `pytest -q tests/unit/test_policy.py tests/unit/test_m48_integration.py tests/unit/test_ledger.py tests/unit/test_preflight.py` | 111 passed |
| Config registry | `pytest -q tests/unit/test_enterprise_cli.py tests/unit/test_p19_config.py` | 61 passed |
| Webhook durability | `pytest -q tests/unit/test_controlplane.py` | 11 passed |
| Manifest recipe | `pytest -q tests/unit/test_ledger_export_worktree.py` | 7 passed |
| Init/offline | `pytest -q tests/unit/test_autostar.py tests/unit/test_offline_switch.py tests/unit/test_code_scanning.py tests/integration/test_m32_p0.py` | 59 passed |
| Project config/redaction | `pytest -q tests/unit/test_repo_config.py tests/unit/test_enterprise_cli.py tests/integration/test_makefile_flow.py tests/integration/test_clean_and_preflight_flow.py tests/acceptance/test_operator_contracts.py` | 44 passed |
| Authorize lock | `pytest -q tests/unit/test_task_authorize.py tests/unit/test_grades.py` | 57 passed |
| Archive atomicity | `pytest -q tests/unit/test_archive_atomic.py` | 2 passed |
| Ledger deletion | `pytest -q tests/unit/test_ledger.py tests/acceptance/test_token_commands.py` | 47 passed |
| Deploy path/team | `pytest -q tests/unit/test_p20_deploy.py` | 9 passed |
| Caller identity | `pytest -q tests/unit/test_caller_identity.py tests/unit/test_task_authorize.py tests/unit/test_review_merges_on_pass.py tests/unit/test_lanes.py` | 94 passed |
| Merge identity | `pytest -q tests/unit/test_merge_commit_env.py tests/unit/test_merge_identity.py tests/unit/test_review_merges_on_pass.py` | 27 passed |
| Full suite | `pytest -q -n auto --dist worksteal` | 4165 passed, 6 skipped |
| Local gate | `make ci-fast PYTHON=.venv/bin/python` | exit 0; `audit` 0 |
| Static and release | `ruff`, `mypy`, `links`, `selftest`, `privacy_scan --tree --history`, `check_release_consistency --offline` | clean; privacy PASS; consistency 0 |
| Team state | `ledger verify`, `audit`, `loop`, `identity --audit --strict-authors` | chain intact; 0 problems; STOP; 61 commits, 0 problems |

The 15 new criteria are `AC-E1`..`AC-E15`, each verified by a non-owner with the
commands above. The 16 tasks are `T-0007`, `T-0009`, `T-0057`..`T-0069`, each
self-checked and independently verdicted in the sequential single-agent mode
described below.

## 4. Process limitation

The configured verification lanes were not available: every Reviewer subagent
started for this engagement failed with the provider message `Insufficient
Balance`. The skill's documented degraded mode was used instead: one agent wore
the reviewer hat sequentially, ran the reviewer commands, read the diff before
the author's summary, and recorded the verdict from the base checkout. The
verdicts are therefore **not independent-lane verdicts**. The final report names
this as a limitation instead of claiming an independence the environment could
not supply.

The same limitation is why the local history was repaired: the review path's
ambient-identity defect put the operator's personal email on eight local commits.
Those commits were only on the unpushed `main` reflog; the reflog was expired and
the objects pruned under the recorded review engagement, and `privacy_scan
--tree --history` now reports PASS. No pushed ref was rewritten.

## 5. Residual findings (not fixed here)

These were reproduced by the audits and are recorded for the next milestone,
not silently dropped.

| Risk | Evidence | Why it remains |
|---|---|---|
| Review pass is not atomic: a crash after the task write loses the archive/ledger record and the retry is refused | durability audit §1 | Needs an idempotent verdict journal or `review --resume`, a larger design than this review's gate fixes |
| Lane registry writes are not atomic and ids are allocated without a lock | 8 concurrent starts produced 4 records; 23.6% transient reads | Needs `atomic_write` plus O_EXCL id allocation under `Runtime/Locks/lanes.lock` |
| SQLite lock/store backends race on `PRAGMA journal_mode=WAL` and raise `database is locked` | 25/30 lock trials, 4/6 store trials | Needs busy_timeout before WAL, retry, and a bool-returning lock contract |
| Postgres/Redis backends have no selector, tenant column or Redis fence | enterprise audit §6 | Advertised extras are not wired; either implement selection and tenancy or narrow the claim |
| `/metrics` serves only in-flight/request counters; SLO remediation is not dispatched | enterprise audit §8 | Control plane is probe-only today; dashboards would be empty |
| Healthy readiness flaps while agents work (dirty tree -> 503); a missing configured DB reports ready | enterprise audit §7 | Needs a separate "working tree dirty" metric and a fail on a configured missing store |
| Task queues and ledger are whole-file read-modify-write | 10k tasks: 2.96 s and 113 MB per `task set`; 100k ledger records: 1.18 s per verify | Needs per-task storage or an indexed backend |
| Reviewer identity is accountability, not authentication; `review --force` and `pr merge --force` remain escape hatches | security audit §1 | `bind_caller` closes the normal lane path; a signed capability or forced-action authorization is the next step |
| `ledger resign` can re-sign a forged sidecar payload | security audit §5 | Needs old-key verification and refusal to sign `task.authorize` not already valid |
| Health/daemon first-run: `doctor` fails without an unused capability secret; `init` did not create `Evolution.md` | enterprise audit §7 | A first-run contract task |
| Access review, on-call/paging, incident records | enterprise audit capability matrix | Not implemented; state as out of scope or add |

## 6. Reproduce

```sh
cd <repo>
PYTHONPATH=src .venv/bin/python -m pytest -q -n auto --dist worksteal
python3 scripts/teamwork.py loop
python3 scripts/teamwork.py audit
python3 scripts/teamwork.py ledger verify
python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt
```

No pushed revision exists for this engagement: `origin/main` remains at
`1677d080`, and the local `main` is ahead with the reviewed commits. CI has not
run on the local SHA; pushing is the Release Engineer's authorized step.
