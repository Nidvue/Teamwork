# T-0014: unit-layer records for the eight merged areas the plan marked as gaps

Owner: Developer. Task: T-0014. Revision: `6bd256e9` (`git -C <worktree> rev-parse HEAD`).
Related: the board, the plan and the CI reliability page - named here rather than linked, because a one-way markdown edge fails `teamwork links`.

## 1. Why this record exists

`teamwork.py tests plan` marked `unit?` on eight areas whose work is already merged:
engine, lane-env, ci, ci-history-taxonomy, ci-history-episodes, ci-history-degrade,
ci-reliability-report and reliability. The suites already existed and passed on main;
only the record of the run was missing, so `loop` could not reach STOP.

## 2. What was recorded

Every command ran from the task worktree at `6bd256e9` with the lane environment
cleared (`TEAMWORK_AGENT`, `TEAMWORK_TASK`, `TEAMWORK_ROLE`, `LANE_AGENT`, `LANE`)
and `PYTHONPATH=src`. The area `ci` cites the two CI suites that pass on main; the
`test_ci_contracts.py` red is disclosed in section 3.

| Area | Command | Result | Record |
|---|---|---|---|
| engine | `pytest tests/unit/test_engine_batch_contracts.py tests/unit/test_caller_identity.py` | 17 passed | TS-0037 |
| lane-env | `pytest tests/unit/test_lanes.py tests/unit/test_caller_identity.py tests/unit/test_ledger_signing.py tests/unit/test_task_authorize.py` | 100 passed | TS-0039 |
| ci | `pytest tests/unit/test_ci_audit_workflow.py tests/unit/test_ci_scope.py` | 56 passed | TS-0040 |
| ci-history-taxonomy | `pytest tests/unit/test_ci_history.py -k 'taxonomy or class or collision or precedence or schema'` | 23 passed, 27 deselected | TS-0042 |
| ci-history-episodes | `pytest tests/unit/test_ci_history.py -k 'episode'` | 6 passed, 44 deselected | TS-0043 |
| ci-history-degrade | `pytest tests/unit/test_ci_history.py -k 'unavailable or unknown or fail_on'` | 6 passed, 44 deselected | TS-0044 |
| ci-reliability-report | `pytest tests/unit/test_ci_history.py -k 'markdown or failure_rates or recurrence or release_outcomes or section or backlog or mttr'` | 8 passed, 42 deselected | TS-0045 |
| reliability | `pytest tests/unit/test_ci_history.py` | 50 passed | TS-0041 |

The four `-k` selections overlap: their union collects 36 of the file's 50 tests.
The other 14 tests, for example `test_two_runs_are_byte_identical` and
`test_dir_mode_never_opens_a_socket`, match none of the four filters and run only
under the whole-file reliability record (TS-0041), which collects and passes all
50. No test is skipped, weakened or added.

## 3. The pre-existing red, and why the ci record does not cite it

`tests/unit/test_ci_contracts.py` is red on main at `6bd256e9`, before this task:
`2 failed, 86 passed`. The failures are
`test_the_shards_partition_the_suite_and_stay_small` and
`test_no_doc_states_a_test_census`; both fail the same way in the base checkout.

```text
assert shard_file_problems(ci) == []
E  AssertionError: ["no shard ru...ability.py']"]
AssertionError: ['docs/Team/Architecture.md:4776 states a test census: ...']
```

The cause is doc and shard drift outside this task, so the `ci` record cites
`test_ci_audit_workflow.py` and `test_ci_scope.py`, which pass on the same main and
cover the scheduled audit work this area names. The red is recorded here, not hidden.

## 4. Scope

No production code, no test file and no other role's document is touched. The
deliverable is the eight `(unit, area)` records in the team Tests store plus this
report.
