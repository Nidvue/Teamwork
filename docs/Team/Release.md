# RELEASE - build, ship, roll back

Owner: Release Engineer. The canonical answer to "how does this get built, shipped,
verified and reverted". Keep it executable: every command here must run as written.

Related: [Project](Project.md) · [Plan](Plan.md) · [Board](Board.md) · [Architecture](Architecture.md) · [Decisions](Decisions.md) · [Archive](Archive.md) · [pi packaging](Pi-Packaging.md) · [Evolution](Evolution.md) | T-0085 unit records (reports/T-0085-unit-layer-records.md)

## Build

| step | command | expected result |
|---|---|---|
| clean checkout | `git clone https://github.com/Nidvue/Teamwork && cd Teamwork` | clean tree |
| dev setup | `make dev` | editable install with dev extras |
| selftest | `python3 scripts/teamwork.py selftest` | `5/5 checks passed`, exit 0 |
| build | `make build` | `dist/teamwork_agents-<version>.tar.gz` and `dist/teamwork_agents-<version>-py3-none-any.whl`, where `<version>` is what `python3 scripts/teamwork.py --version` prints (read it from `src/teamwork/version.py`; the filenames follow it and are never pinned here) |
| verify | `make verify` (runs `scripts/verify_release.py`) | every bundled skill file (`teamwork/data/SKILL.md`, roles, references, templates) is present in the wheel and the sdist, the wheel metadata declares no ungated `Requires-Dist`; clean-venv install; `teamwork --version`, `teamwork selftest`, the full gate loop to `STOP` and a temp-dir `teamwork init` all pass; `dist/SHA256SUMS` is written last, only after every check passed (in the Release workflow the `build` job then *extends* that one file over the artefacts and both SBOMs - see [Release assets](#release-assets-one-manifest-one-name)) |
| pi package | `make package` | `dist/@nidvue/teamwork` pi bundle (built by `scripts/build_pi_package.py`) |
| provenance | GitHub Actions attestation (release workflow) | `gh attestation verify <file> --repo Nidvue/Teamwork` |

## CI gates

| gate | command | blocks a merge? |
|---|---|---|
| lint | `ruff check . && ruff format --check .` | yes |
| identity | `scripts/teamwork.py identity --audit --range <base>..HEAD` | yes (team-domain commits) |
| committer guard | `scripts/teamwork.py identity --guard-committer --range <before>..<head>` | yes |
| typecheck | `mypy src/teamwork` | yes (`ci.yml` carries no `continue-on-error`; `tests/unit/test_ci_typecheck_gate.py` pins it) |
| unit + integration | `pytest tests/unit tests/integration -q` | yes |
| acceptance | `pytest tests/acceptance -q` | yes |
| coverage | `pytest --cov=teamwork --cov-fail-under=84` | yes, as part of `test` |
| matrix | ubuntu py3.11/3.12/3.13, macOS py3.13, Windows py3.13 (five cells) | yes |
| build | `python -m build && python scripts/verify_release.py` | yes |
| privacy | `python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt`; `make privacy` adds `--stores`, the gitignored team memory stores every lane injects, which no CI job can see | yes (CI covers the three git sources; the store scan runs in the local gate) |
| docs | `teamwork links` + `mkdocs build --strict` (in `docs.yml`) | yes |
| release consistency | `python scripts/check_release_consistency.py --offline` (the `release-consistency` job in `ci.yml`) | yes (a registered required check) |
| release consistency (online) | `python scripts/check_release_consistency.py --online` (the `consistency` job in `release.yml`) | yes (on a `v*` tag) |

The `release consistency (offline - docs + tags + version)` context **is
registered** in the branch protection of `main` - measured, not quoted:
`gh api repos/Nidvue/Teamwork/branches/main/protection --jq
'.required_status_checks.contexts|length'` prints `20`, with `strict=true`. The four
newest are the `test (ubuntu-latest / py3.10)` and `test (ubuntu-latest / py3.12)`
lanes and the two CodeQL contexts `Analyze (python)` and `Analyze (actions)`; read the
list, never this number.
It can only be *blocking* when the gate can actually run, and that is a
re-runnable condition, not a date:

- the checker and its exception file must be in the tree -
  `git ls-tree HEAD scripts/check_release_consistency.py release-exceptions.json`
  prints one line for each. Without the checker the job cannot run and exits
  2, so a merge to `main` would be blocked by a check that has nothing to run.
- the gate must be green - `python3 scripts/check_release_consistency.py --offline`
  prints `# release consistency: 0 problem(s)` and exits 0. A red gate is
  repaired, never softened; the gate is not weakened with `|| true` or
  `continue-on-error` to let a merge through.

Read those two commands instead of trusting a sentence about what has landed.

### The `release` layer's changelog record (R7)

R7 - every tagged version has exactly one `CHANGELOG.md` section - carries a
`release`-layer record, `TS-0141` (`teamwork.py tests list --layer release --area
changelog`). The record scopes the checker to that one rule, so drift in another
rule cannot be read as a changelog defect and a changelog defect cannot hide
behind one:

```sh
venv/bin/python scripts/check_release_consistency.py --offline --json |
  venv/bin/python -c 'import json,sys;d=json.load(sys.stdin);r=[x for x in d["rules"] if x["id"]=="R7"][0];print(r["status"],r["detail"]);sys.exit(0 if r["status"]=="ok" else 1)'
```

At `439d4d8f` it prints `ok 28 tagged version(s) have exactly one CHANGELOG.md
section` and exits 0, while the unscoped gate exits 1 on `R2 DRIFT: HEAD version
1.5.17 is not greater than tag v1.5.17` - the version-bump area, owned by a
different task, reported rather than silenced.

The consistency gate checks ten rules, R1-R10, and runs twice on purpose. In
`ci.yml` it runs **offline**: R1, R2, R6, R7, R9 and R10 evaluate from the tree
and the tags, and R3/R4/R5/R8 print `SKIP` with the reason, because the npm
registry, the GitHub API and PyPI need credentials and rate-limit headroom that
do not belong in every pull request.
The **online** half - the same checker with `--online` - runs in
`.github/workflows/release.yml`, in the `consistency` job named `release
consistency gate (online, before anything is published)`, before anything is
published; `git grep -c 'release consistency gate (online, before anything is
published)' .github/workflows/release.yml` prints `1`. R3/R4/R5 therefore
evaluate there, where the registry credentials and the rate-limit headroom are
available, and print `SKIP` only in the offline runs of `ci.yml`.

## Release candidate gate

The gate is measured on a revision that is reachable from the default branch - never
on a detached head or a discarded amend, because such a revision can never ship. The
table carries no pinned revision: it is a description of what each gate must print,
and the revision it applies to is always the head you are about to tag -
`git rev-parse --short HEAD` (equivalently `git log --oneline -1`). Re-run every row
on that head before a tag and read each result from the command, never from this page.

| gate | command | what a passing result prints |
|---|---|---|
| build | `python -m build && python scripts/verify_release.py` | `verify_release: OK - release verified` and `wrote dist/SHA256SUMS`; the two digests in that file are the values to record |
| selftest | `python3 scripts/teamwork.py selftest` | `teamwork selftest: 5/5 checks passed`, exit 0 |
| unit + integration + acceptance | `pytest -q` | every test passes; the only legitimate skips are the console-script check (covered by `verify_release.py`) and the two that need the gitignored team tree, so read the skip reasons rather than a count |
| lint + format | `ruff check . && ruff format --check .` | `All checks passed!`; `... files already formatted` |
| typecheck | `mypy src/teamwork` | `Success: no issues found` |
| privacy | `privacy_scan.py --tree --history --allow .github/privacy-allow.txt` | `PASS - 0 finding(s) in tree, history`, exit 0; `privacy_scan.py --stores` -> `PASS - 0 finding(s) in stores` |
| docs | `teamwork links` + `mkdocs build --strict` | `# issues: 0`; the strict build finishes without a warning |
| identity | `teamwork identity --audit --range origin/main..main` | `# commits: 0 | problems: 0` on a clean push, and `problems: 0` otherwise |
| code scanning | `teamwork code-scanning` | `- no open alert`. Any open `error`/`critical`/`high` alert is a red gate and is filed to the role that owns the file, never dismissed (`D-20261020-SEC-1`, below) |

The privacy row is quoted with `--allow` because that is what CI and `make privacy`
run. The allowlist exempts two quoted path families (the pi install tree and one
operator user name) and three fabricated probe values a reviewer quoted as evidence;
every pattern rule still fires on the same line.

The code-scanning row no longer quotes a triage. `D-20261020-SEC-1` originally
triaged alerts #2 and #3 (`py/clear-text-logging-sensitive-data` on
`scripts/privacy_scan.py`) as false positives; the reporting path was then refactored
instead (`04c8905e65d52988f32b7cb10bd6250e239fb307`, T-0053: the raw value lives on the `Finding` object as an
attribute, never as an item, and every sink names the rule, not the value). The forge
reports all three alerts as `fixed`, not `dismissed`, so `teamwork code-scanning`
prints `- no open alert`. The decision stays in [Decisions](Decisions.md) as the record
of that triage; it is not the current answer.

## Release candidate: v1.8.2 (2026-12-09) <!-- release-consistency: illustrative -->

The candidate moves `src/teamwork/version.py` to `1.8.2`, adds the `[1.8.2]` <!-- release-consistency: illustrative -->
CHANGELOG section for the GHCR lowercase fix, and runs the gate in the table above
on the branch head. No tag exists yet: the CEO cuts `v1.8.2` <!-- release-consistency: illustrative -->
after the Reviewer merges, and the Release and ghcr runs on that tag are the proof.

| gate | result on the candidate |
|---|---|
| build + verify | `python -m build && python scripts/verify_release.py` -> `verify_release: OK - release verified`, exit 0 |
| artefact digests | wheel `808310b807f5dc996067b1058d37379f96e8a93d9bca01678d9b3611aa55b42e`, the digest of the 1.8.2 wheel built from this revision; the sdist digest is written by the build to `dist/SHA256SUMS` and cannot be embedded here, since the sdist contains this page |
| pytest (release surface) | `pytest -q tests/acceptance/test_acceptance_ci_contracts.py tests/unit/test_release_consistency.py` -> 129 passed; the full suite fails inside a lane worktree because the inherited lane agent (`Release-Engineer-1`) is not a member of each fixture roster (`unknown task author`), which is environment, not this diff |
| lint + format | `ruff check .` -> `All checks passed!`; `ruff format --check .` -> `578 files already formatted` |
| typecheck | `mypy src/teamwork` -> `Success: no issues found in 89 source files` |
| release consistency | `scripts/check_release_consistency.py --offline` -> exit 0, `# release consistency: 0 problem(s)` |
| privacy | `scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` -> `PASS - 0 finding(s) in tree, history` |

The gate is green on this revision. `R9` reads the two planned-version lines above
as illustrative with the house marker, the same one `docs/Team/Project.md:97` uses;
the marker is required because the tag does not exist until the CEO cuts it after
the merge, so a pre-tag candidate cannot satisfy the rule from the tag side. `R2`
reads HEAD `1.8.2` as newer than the newest tag.

Measured in the task worktree under
`Runtime/Worktrees/Release-Engineer-1/T-0002`. The lane environment must be cleared
first: with `TEAMWORK_AGENT=Release-Engineer-1` and the main checkout's `PYTHONPATH`
inherited, the suite fails, because the test fixtures build sample
projects whose roster does not contain the lane agent (`unknown task author
'Release-Engineer-1'`). `env -u TEAMWORK_AGENT -u TEAMWORK_LANE
-u TEAMWORK_LANE_AGENT -u TEAMWORK_TEAM -u TEAMWORK_ROOT -u PYTHONPATH pytest -q`
is the run the table above records.

### The Windows shard map covers every test file

The Windows cell runs 13 path shards, and a shard's `paths` glob is the only
thing that decides which files run there. The check is the same expansion CI
uses: every token in every Windows row is globbed over the tree, a directory
resolves to its `test_*.py` files, and the union is compared with every
`test_*.py` under `tests/` (`tests/unit/test_ci_contracts.py::shard_file_problems`).

At `ab1b6bbb` the expansion names **324 test files, 324 reachable, 0 in no
shard and 0 in two shards**:

| shard | files | shard | files |
|---|---|---|---|
| `unit-a-c` | 47 | `integration-a-l` | 22 |
| `unit-d-f` | 22 | `integration-git-heavy` | 5 |
| `unit-g-k` | 22 | `integration-git-mutants` | 2 |
| `unit-l` | 19 | `integration-m-z-rest` | 32 |
| `unit-m-o` | 29 | `acceptance` | 23 |
| `unit-p` | 35 | | |
| `unit-q-r` | 24 | | |
| `unit-s-z` | 42 | | |

The sandbox, contribute and widget suites are named, not implied:
`tests/unit/test_sandbox*.py` (7 files) is in `unit-s-z`,
`tests/unit/test_contribute_*.py` (3) is in `unit-a-c`,
`tests/integration/test_sandbox_*.py` (3) and `test_widget_survives.py` are in
`integration-m-z-rest`, and `tests/acceptance/test_sandbox_contract.py` and
`test_widget_survives_session_replacement.py` are in `acceptance`.

The four red jobs of run `47534091905` - `test (macos-latest / py3.13)`, and the
Windows `acceptance`, `integration-m-z-rest` and `unit-s-z` lanes - are therefore
not a shard gap: every file those lanes run is named above. The run's own log is
UNVERIFIED here (no GitHub CLI in this environment); the local repros recorded on
the developer and tester queues at `ab1b6bbb` are real test failures in the same
files (sandbox suite 15 failed / 78 passed, unit portability 32 failed / 27
errors), so the lanes need the fixes, not another path in the matrix.

Local parity for the typecheck gate is a known gap, not a shipped one. CI's
`typecheck` job runs `python -m mypy src/teamwork` on `ubuntu-latest`, while
`make release-check` does not run mypy, so a Windows-only mypy error can pass the
one-shot local gate. The one-line fix is to add the existing `typecheck` target
to `release-check`; `Makefile` is a closed path, and this environment has no
`TEAMWORK_LEDGER_KEY_ENV`, so `teamwork.py authorize release-engineer T-0001`
cannot sign a record. No authorization was fabricated and the change is not in
the tree; the parity gap stays open until a signed authorization exists.

### Trigger policy - code in, prose and media out

On a **push to `main`**, a documentation or image-only change must not run the
code matrix. `ci.yml` has **no `paths-ignore`**: the workflow always fires on
`main`, on a `v*` tag and on every pull request, and a `scope` job classifies
the changed paths. The prose/media set is: `docs/**`, the root prose files
(`README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`,
`CODE_OF_CONDUCT.md`, `AGENTS.md`), `LICENSE`, `CITATION.cff`, `assets/**` and
`mkdocs.yml`. A push that touches nothing outside that set skips the code jobs;
every shipping path (`src/`, `scripts/`, `tests/`, `roles/`, `references/`,
`templates/`, packaging, `.github/workflows/`, `SKILL.md`) still runs the full
matrix.

`paths-ignore` was removed because it was the wrong tool: a workflow-level
ignore skips **every** job in the file, including the `release-consistency`
gate, whose whole subject is prose that disagrees with a tag, `version.py` or
`CHANGELOG.md`. A gate skipped exactly when the documentation drifts is
worthless. The `scope` job replaces it: the cheap jobs skip, the gate does
not. `docs.yml` still triggers on the same prose/media set (`paths:`) and runs
the checks that matter for prose: `teamwork links`,
`privacy_scan.py --tree --history` and `mkdocs build --strict`. The `scope`
prose set and that workflow's `paths:` list must stay identical.

The `scope` job measures the change set from `github.event.before` to
`github.sha`. When `before` is unusable - the all-zero sha of a first push, or
a sha that no longer exists after a rewritten history - the change set is
measured from the merge base with the default branch instead. When even that
base is **not behind** HEAD the change set is **undetermined**, and the code
jobs **run**: an unknown change set must never silently skip the matrix. The
only case with a determinate change set and no usable base is a **root
commit** (HEAD has no parent): every file it carries is the change set, and it
is listed with `git diff-tree --root`. Every change set is measured with
`--no-renames`, so a rename is seen as a delete plus an add and **both** paths
are classified. Without it, rename detection reports only the *destination*:
a push that moved `src/teamwork/foo.py` to `docs/foo.md` would list only the
prose path, be classified as prose, and skip the matrix on a change that
removed shipping code. A push whose remote already holds HEAD
- which is the normal state after a push, because `origin/main` then points at
the pushed SHA - is therefore *undetermined*, not "prose only", and the matrix
runs.

On a **pull request both workflows always run**, regardless of paths: branch
protection requires every check to be *reported* on the head (read the list with
`gh api repos/Nidvue/Teamwork/branches/main/protection --jq
'.required_status_checks.contexts[]'`), and a path-filtered skip reports nothing, so a
docs-only PR would wait forever. The path filter is a push-time cost optimisation, not
a merge gate. Evidence: PR #16 (docs only) ran CI and Docs on its head `0e00001`, both
success; the Docs-only push `39175948257` ran only Docs, success.

| change touches | on push to `main` | on a PR |
|---|---|---|
| `src/**`, `scripts/**`, `tests/**`, packaging | CI full matrix | CI + Docs |
| `.github/workflows/**` | CI full matrix | CI + Docs |
| `roles/**`, `references/**`, `templates/**`, `SKILL.md` (shipped in the wheel) | CI full matrix | CI + Docs |
| `docs/**`, root prose files, `LICENSE`, `CITATION.cff` | scope skips the code jobs; the consistency gate and Docs still run | CI + Docs |
| a rename **out of** a shipping path (e.g. `src/**` -> `docs/**`) | scope sees both paths (`--no-renames`): the code jobs run | CI + Docs |
| `assets/**` (images, banners, the social preview) | scope skips the code jobs; the consistency gate and Docs still run | CI + Docs |

`workflow_dispatch` stays enabled on both, so the full matrix can be forced on a
prose-only change when it is genuinely warranted.

A **tag push** (`v*`) runs the `release-consistency` gate and the tag-sensitive
checks; the tagged commit already passed the matrix as a `main` push, and
`release.yml` re-runs pytest on the tag. R2 itself applies the tag set frozen
in `docs/Team/Architecture.md` section 11.2.2 (`S = A - O`: the version tags
reachable from HEAD, minus the tags that point at HEAD), so the tag a build
publishes is never compared with itself. The **checker** computes that set;
the workflow does not re-implement the rule, and it does not parse the
checker's findings to soften them. Every other finding - a genuine drift, an
unreadable input - still fails the job.

### The gate's exit codes

| situation | exit | what the job prints |
|---|---|---|
| the checker is not in the tree | 2 | `the release consistency checker is not in the tree (scripts/check_release_consistency.py is absent), so the gate cannot run` |
| a rule drifted (R2, R6, R7, R8, R9) | 1 | `::error::<RULE> DRIFT: <detail>` per finding, then `# release consistency: N problem(s)` |
| an input the gate reads could not be read | 2 | `::error::an input the gate reads could not be read (checker exit 2)` |
| everything agrees | 0 | one line per rule, `# release consistency: 0 problem(s)` |

A missing checker is an **unreadable input**, not a skip: the gate fails with
exit 2 and says plainly that the checker is absent. It is never downgraded to
a pass.

## Remote merge policy (2026-10-19)

- Existing reviewed merge commits stay on `main`; they are not rewritten.
- Every future change: branch -> push the branch -> open a GitHub PR -> all
  required checks green on the PR head -> **integrate locally with the role
  identity** -> push `main` -> delete the branch.
- Do **not** use any GitHub merge button. Every host button stamps the signed-in
  account into the commit it creates - squash as the author, rebase as the
  committer - and that fails the privacy gate on history. Since 2026-10-20 the forge
  has squash and merge commits *off* and rebase on (`gh api repos/Nidvue/Teamwork` ->
  `allow_squash_merge=false`, `allow_merge_commit=false`, `allow_rebase_merge=true`,
  `delete_branch_on_merge=true`); the host also needs one method enabled, so the
  guard, not the setting, is what protects `main`.
- Locally: `git merge --squash <branch>` and commit as the repository's configured
  pair, or `teamwork.py pr merge --squash`, which does exactly that for you (the
  role mailbox only under `TEAMWORK_COMMIT_IDENTITY=role`).
- `main` keeps: **0** required approvals (measured 2026-11-17, was 1 - open drift 4
  below), 23 required checks (the release-consistency context was added to the 15
  before it, then the ubuntu `py3.12`/`py3.13` lanes, the eight windows `py3.13` shards
  and the `Analyze (python)` / `Analyze (actions)` contexts brought it to 23), strict
  up-to-date, no force-push, no deletion, `required_linear_history` disabled so the
  existing merge commits do not need an admin bypass. The required check list is
  measured, not quoted; the committer guard (`identity --guard-committer`) reports a
  stamped account on the push, and `identity --audit` accepts a forge rebase committer
  (`noreply@github.com`) only when the author is a canonical role mailbox.
- `enforce_admins` is `false` and the repository has **one** collaborator with admin
  (`gh api repos/Nidvue/Teamwork/collaborators`). That is the single-owner caveat
  `references/Remotes.md` asks to be stated here: `required_approving_review_count`
  was `1` (now `0`, open drift 4) and cannot be satisfied by the only account, so the
  admin bypass is the escape, and a
  local merge pushed straight to `main` does not wait for the protection rules at
  all. The push path is guarded by the checks that run **on the push** - `committer
  guard`, `privacy scan`, `release consistency` - and by the Reviewer's verdict; the
  required checks block the host-PR path. Every bypass is a governance event: who,
  when, which revision, and why the Reviewer verdict stands in for the host approval.
  A second account with review rights is the preferred fix and removes the bypass.
- Measured state, and what is still unprotected: the **Integrity drift check**
  section below.

### What the identity audit accepts, and why (T-0010)

`identity --audit --range origin/main..main` on the unpublished line reported 16
problems that the team's own merge policy produces, so the gate was red on a clean
policy-conforming history. The four cases below are accepted by
`audit_commit_identities` (`src/teamwork/engine.py`), which since T-0117 requires no
`Acting role:` trailer at all and rejects only one that disagrees with the author;
each case is proved by a named test in `tests/unit/test_commit_identity.py`. See [Architecture](Architecture.md#11-release-consistency-contract)
for the contract this gate belongs to.

| # | Case | Decision | Reason |
|---|---|---|---|
| 1 | `committer differs from author` where the committer is a **canonical role mailbox** (`ROLE_DISPLAY` -> `role_identity`, e.g. `Reviewer <reviewer@agents.nidvue.com>`) | **accepted**, and the output still prints `(landed by <role>)` | A lane landing a peer's reviewed work commits as its own role mailbox: that *is* the local merge policy. A committer that is not a role mailbox (a personal address) and differs from the author stays a **FAIL**. |
| 2 | a commit carrying **no** `Acting role:` line | **accepted** - no line is required from any author | The message a commit carries names no agent (decision 2026-11-11), so the mailbox is the identity and `build_commit_message` writes neither trailer; demanding one failed every commit the tool makes. A present `Acting role:` or `Role:` line that does not resolve to the author's own role stays a **FAIL** (measured at `1c90ac5195be`: role-mailbox author, no trailer -> `problems: 0`; same commit with `Acting role: Reviewer` on a Developer mailbox -> `problems: 1`). |
| 3 | a **two-parent** `chore(merge): ...` commit with an **empty body** | **accepted** like every other commit - the empty-body exemption went with the rule it served | Row 2 requires no line, so there is nothing left to exempt: `_is_content_free_team_merge` and `_RE_MERGE_SUBJECT` were deleted with it, and the case stays green without them (`5016c9ba3112ef0e32fefc30b1d4ec9fd7cf67e1` audits clean). |
| 4 | a **single-parent** `chore(merge)` commit with an empty body | **accepted** - the former **FAIL** discriminated the deleted exemption, not a defect | A merge-shaped subject never decided the identity question: measured at `1c90ac5195be`, a role-mailbox author with a single parent, a merge subject and no trailer -> `1 commit \| problems: 0`, proved by `tests/unit/test_commit_identity.py::test_a_single_parent_commit_without_a_trailer_passes`. |

Re-stamping the existing history was refused: it rewrites every descendant sha, and
`docs/Team/Archive.md` pins each landed PR's merge revision.

## Integrity drift check (2026-10-25)

The pipeline is read, not assumed. Each row is a command and its result on `main` at
`14fb51e5cf422f02e2e807da6902569b4f69f7e3`. Re-run them; a drift is fixed in the same change-set, or filed as a task and
named here with its id - never left silently unprotected.

### 1. The `scope` prose set and the `docs.yml` `paths:` list are one list

| reading | value |
|---|---|
| `scripts/ci_scope.py` `PROSE_PATHS` | `docs/`, `assets/`, `README.md$`, `CHANGELOG.md$`, `CONTRIBUTING.md$`, `SECURITY.md$`, `CODE_OF_CONDUCT.md$`, `CITATION.cff$`, `LICENSE$`, `AGENTS.md$`, `mkdocs.yml$` (the module owns it; `ci.yml` runs it, it no longer carries an inline copy) |
| `docs.yml` `paths:` | `docs/**`, `assets/**`, `README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`, `CITATION.cff`, `LICENSE`, `AGENTS.md`, `mkdocs.yml` |
| as path sets | identical - 11 members, module-only `[]`, `docs.yml`-only `[]` |
| 13 probe paths through the module and `docs.yml` (5 prose + 8 code) | 0 disagreements: `docs/x`, `assets/`, `README.md`, `LICENSE`, `mkdocs.yml` are prose in both; `README.md.bak`, `docsx/a.md`, `assetsfoo/x.png`, `SKILL.md`, `NOTICE`, `release-exceptions.json`, `src/teamwork/cli.py`, `.github/workflows/ci.yml` are code in both |

The `$` anchors are load-bearing: the file members are exact names, so `README.md.bak` is
code, not prose. Of the 17 tracked root files (`git ls-files | awk -F/ 'NF==1'`), 9 are
list members - `AGENTS.md`, `CHANGELOG.md`, `CITATION.cff`, `CODE_OF_CONDUCT.md`,
`CONTRIBUTING.md`, `LICENSE`, `README.md`, `SECURITY.md`, `mkdocs.yml` - and the other 8
are matched by neither list: `.editorconfig`, `.gitattributes`, `.gitignore`, `Makefile`,
`NOTICE`, `SKILL.md`, `pyproject.toml`, `release-exceptions.json`. `NOTICE` is therefore
not the only one; it carries no link and no site page, `ci.yml`'s privacy job still scans
it on every code push, and an unclassified path falls towards *running* the matrix, never
towards skipping it.

### 2. Every command a workflow runs exists in this tree

0 missing over `ci.yml` (19 `run` blocks), `docs.yml` (4) and `release.yml` (8). Every
path they name exists - `scripts/teamwork.py`, `scripts/privacy_scan.py`,
`scripts/verify_release.py`, `scripts/check_release_consistency.py`,
`.github/privacy-allow.txt`, `docs/requirements.txt`, `tests/{unit,integration,acceptance}`
- and every flag is in the script's own `--help` (`privacy_scan.py --tree --history
--allow`, `check_release_consistency.py --offline|--online --json`,
`teamwork.py identity --audit|--guard-committer --range`, `teamwork.py links`).
Re-measured 2026-10-28 after the npm publish job landed: `ci.yml` 19, `docs.yml` 4,
`release.yml` **14** `run` blocks (`python3 scripts/build_pi_package.py` and
`npm install -g npm@11.5.1` are the two new commands, both in the tree and in `PATH` on a
GitHub-hosted runner).
`pytest`, `build` and `mkdocs` come from `.[dev]` (`pytest>=8,<10`, `pytest-cov>=5,<8`,
`build>=1.2,<2`) and `docs/requirements.txt` (`mkdocs-material>=9.8.2,<10`). No workflow
invokes `make`, and every target named on this page exists in the `Makefile`.

One reproducibility defect sits in that job list: the `lint` job installs ruff with
`python -m pip install --upgrade ruff` (`ci.yml:192`), ignoring the project's own
`ruff>=0.9,<0.18` pin (`pyproject.toml:45`). The newest ruff on PyPI on 2026-10-25 is
0.17.2, inside the range, so the required check is correct today and leaves the pin the
day 0.18.0 ships - on a revision that changed nothing. Filed: `release-engineer` T-0002.

### 3. Actions are pinned, and no deprecation is pending

Every `uses:` in the three workflows is a 40-hex SHA. Measured 2026-10-28 with
`grep -hoE "uses: [^ ]+" .github/workflows/*.yml | sort -u | wc -l`: **11** distinct pins,
each resolving to a real commit (`gh api repos/<owner>/<repo>/commits/<sha>`), and **10 of
the 11** equal the commit their file comment names
(`gh api repos/<owner>/<repo>/git/ref/tags/<v>`, which needs the tag object dereferenced
for `attest-build-provenance`). The new pin is `actions/setup-node@949feb24...` (`v7`),
which `gh api repos/actions/setup-node/git/ref/tags/v7` reports as a commit object with
exactly that sha. The one that lagged, `actions/setup-python@v7`, moved on 2026-11-04:
it was pinned `5fda3b95` (2026-07-20) and is now `6d4fd22b` (the action release
7.1.0, 2026-10-22; its tag ref resolves to that commit) through dependabot PR #31,
merged locally at `35c831984fac093d1b77c58693ce5c3ccb8d096b` (T-0024), so its comment and its tag agree again. A pin
is frozen until a reviewed bump moves it; the next drift check starts from these 11.

Annotations on the last five runs (`gh run list -L 5 --json databaseId,conclusion,headSha`
then `gh api repos/Nidvue/Teamwork/check-runs/<id>/annotations`) carry **one** `notice`
and no warning or error: "the ubuntu-latest label will migrate to Ubuntu 26 beginning
October 19, 2026"
([actions/runner-images#14748](https://github.com/actions/runner-images/issues/14748),
accessed 2026-10-25). No deprecated action, no deprecated runner expression, no
`ACTIONS_ALLOW_USE_UNSECURE_NODE_VERSION` anywhere in the three files. That date has
already passed, and the newest green ubuntu lanes ran 2026-10-22 - read the first ubuntu
run after it. A SHA pin is runner-image independent, so no `uses:` changes for it.

Two CI runs failed on 2026-10-21 (`1c8836d6ba109c0ab2f5b551e70736e0a74543aa`, `842da77325b88402464b4ca3e29aca53d9ba891a`) and they are not one defect class.
`1c8836d6ba109c0ab2f5b551e70736e0a74543aa` had three failing `windows-latest` lanes - a payload-digest assertion and
`test_dry_run_prints_without_executing`, i.e. test defects, not runner deprecations.
`842da77325b88402464b4ca3e29aca53d9ba891a` had **four** failing checks: those same three `windows-latest` lanes (`py3.9`,
`py3.11`, `py3.13`) plus `committer guard (no account stamped into main)` in the `CI`
workflow - run `39662780079`, job `119439857709`, failing step "Guard the committer of the
pushed revision" - i.e. an identity-gate failure, not a test defect. Recorded separately on
purpose: folding it into "three test lanes" would hide a gate class from this drift record.
All 11 lanes are green again at `14fb51e5cf422f02e2e807da6902569b4f69f7e3`.

### 4. The forge still matches `references/Remotes.md`

Measured 2026-10-25, re-measured 2026-10-26 after the forge hardening (`ceo` T-0010), with
`gh api repos/Nidvue/Teamwork/branches/main/protection`, `gh api
repos/Nidvue/Teamwork`, `gh api repos/Nidvue/Teamwork/actions/permissions`,
`.../actions/permissions/workflow`, `gh api repos/Nidvue/Teamwork/rulesets`,
`gh api repos/Nidvue/Teamwork/rulesets/<id>` and `gh api
repos/Nidvue/Teamwork/tags/protection`:

| policy | measured | verdict |
|---|---|---|
| no force-push | `allow_force_pushes.enabled=false` | ok |
| no branch deletion | `allow_deletions.enabled=false` | ok |
| required checks, strict | `strict=true`, 23 contexts (re-measured 2026-11-17; was 20) | ok |
| >= 1 non-author approval, stale dismissed | `required_approving_review_count=0` (was `1`), `required_pull_request_reviews != null`, `dismiss_stale_reviews=true`, `require_last_push_approval=false` | **drift** - the review requirement exists but demands zero approvals, so a host PR merges without one -> open drift 4 |
| the whole matrix is required | all 13 `test` lanes are contexts (ubuntu `py3.11`/`py3.12`/`py3.13`, macos `py3.13`, eight windows `py3.13` shards; the `py3.10` lane is gone), and the two CodeQL contexts `Analyze (python)` / `Analyze (actions)` block a merge as well | ok - closed by `ceo` T-0010; the lanes run *and* block |
| no merge commits on the default branch | `required_linear_history.enabled=false` | **drift**, rationale only in this page -> `ceo` T-0005 |
| one canonical merge shape, host buttons off | `allow_squash_merge=false`, `allow_merge_commit=false`, `allow_rebase_merge=true`, `delete_branch_on_merge=true` | ok - the `references/Remotes.md` rebase-only variant; the host stamps the signed-in account and the required `committer guard` catches it |
| admin bypass only as a recorded event | `enforce_admins.enabled=false`, one admin collaborator | ok with the caveat stated above |
| protected `v*` tag, CEO only | one active ruleset `protect v* release tags` (id `25840176`, `target=tag`, condition `refs/tags/v*`, rules `deletion` + `non_fast_forward` + `update`, `bypass_actors -> []`, `current_user_can_bypass=never`); `tags/protection -> HTTP 404` is the retired endpoint the ruleset replaces | ok - closed by `ceo` T-0010 |
| least-privilege CI | `default_workflow_permissions=read`, `can_approve_pull_request_reviews=false`; `allowed_actions=all`, `sha_pinning_required=true`, and `grep -ho 'uses: *[^ ]*' .github/workflows/*.yml \| sed 's/uses: *//' \| sort -u` -> 10 distinct actions, every one a 40-hex SHA (0 tag refs) | ok - the forge enforces the pinning the tree already has, closed by `ceo` T-0010 |
| code scanning as a gate | CodeQL default setup `configured` (`actions`, `python`) and both `Analyze (python)` and `Analyze (actions)` are required contexts | ok - closed by `ceo` T-0010 |

### 5. The hooks refuse a plain commit

In a throwaway clone under this worktree's `Scratch/` (`git clone --shared` ->
`Scratch/clone`, never the repository itself), on `main` at `14fb51e5cf422f02e2e807da6902569b4f69f7e3`:

| command | result |
|---|---|
| `teamwork.py hooks status` | `pre-commit absent`, `pre-push absent` |
| `teamwork.py hooks install` | `pre-commit installed`, `pre-push installed` |
| `echo x >> README.md && git commit -am ...` on `main`, personal identity | **refused, exit 1**: `teamwork: refusing to commit on 'main': it only receives merges performed by the Reviewer.`; `git log` still `14fb51e5cf422f02e2e807da6902569b4f69f7e3` |
| the same commit on a new branch | accepted, exit 0, and no warning when that personal identity is the repository's configured pair |

The branch rule blocks; the identity rule warns by design - `check_commit` in
`src/teamwork/hooks.py` is documented as "R1 default branch, R2 large non-LFS blob, R3
identity (a warning, never a block)". Identity is enforced on the push instead, by the required `committer guard` and
the fast `identity` job in `ci.yml` (author + committer audit on the pull-request
range).

### 5a. Recovering a checkout whose hooks are absent or foreign

`make dev` (and `make init`) runs `teamwork.py hooks install` with the editable
install, so a fresh checkout is guarded from its first commit. When
`teamwork.py hooks status` prints `pre-commit absent` or a stage as `foreign`,
repair it with `teamwork.py hooks uninstall` (removes only hooks this tool
installed, never a foreign one) and then `teamwork.py hooks install`; `hooks
status` must print `installed` for both stages. The hooks are a convenience, not
the gate: the `identity` job in `ci.yml` and the required `committer guard` still
refuse the revision on the forge.

The fast `identity` job (context `identity gate (authors + committer)`) is the
first required check once it is on `main`. A required context that has never run
blocks every open pull request, so register it in the same step that merges it:

```sh
gh api -X POST repos/Nidvue/Teamwork/branches/main/protection/required_status_checks/contexts \
  -f 'contexts[]=identity gate (authors + committer)'
```

### 6. Release truth: `v1.3.0` - any role scales, one holds the memory pen

| fact | command | value |
|---|---|---|
| the version the package claims | `grep __version__ src/teamwork/version.py` | read it from the command: it is the tree's version, which after a tag runs one patch ahead of the newest tag, so no literal is written here |
| the newest tag | `git tag --sort=-v:refname \| head -1` | read it from the command, never here: after the first landing past a tag every older version is stale prose under R6, so this row names no tag at all. The admitted exception is listed in `release-exceptions.json` |
| the tag on the released head | `git rev-parse v1.3.0^{commit}` | `334e96cb4c473ec9f2ee3201c72cf682cc48f326`; `git tag --points-at HEAD` is empty because the tree carries the next change-set |
| `CHANGELOG.md` | `grep -n '^## \[1.3.0\]' CHANGELOG.md` | read the line from the command: it moves whenever a section is added above it. The section is dated 2026-10-28 with the compare link `v1.2.1...v1.3.0`, and the unreleased 1.4.0 section sits above it |
| the offline gate | `python scripts/check_release_consistency.py --offline` | exit 0, `# release consistency: 0 problem(s)` |
| the online gate | `python scripts/check_release_consistency.py --online` | exit 0 on the tagged revision (R3/R4/R5/R8 read the registry and the forge) |
| the CI/release record | `gh run list --workflow Release` on the pushed tag | the run id and conclusions on that SHA are the post-push record |

`1.3.0` is cut from reviewed `main` and adds three things: **any role** can run
several instances (`instance add|list|retire`) against one shared
`Roles/<Role>/` memory, **one instance at a time revises that memory**
(`memory claim|release|renew|status`, `Runtime/Locks/memory-<Role>.claim`), and a
lease that runs long is **contested by a peer and ruled by the CTO**
(`memory contest|extend|revoke`; the arbiter folds to the CEO when the CTO is
unstaffed, and a party never rules its own lease). No protocol gate changed. The
tag push runs `release.yml`'s online consistency gate, the test matrix,
build/attest and the GitHub Release.

Rollback needs no index: install the wheel asset of the tag you want.

### Open drift

Closed rows stay in the table with the command that closed them; row 4 is the
only open drift.

| # | drift | status / evidence | owner / task |
|---|---|---|---|
| 1 | ~~the R8 marker is missing at `docs/Team/Decisions.md:1284` - blocks every release~~ | **closed** - `grep -n 'release-consistency: channel-unavailable' docs/Team/Decisions.md` prints `125` and `1132`; the marker is present in both decision records | `ceo` T-0004 |
| 2 | ~~`required_linear_history=false`, rationale not in `Decisions.md`~~ | **closed** - `grep -n 'required_linear_history' docs/Team/Decisions.md` prints `312`, `314` and `316` inside `D-20261019-CEO-4` (record at `:304`): options, decision and measured forge state | `ceo` T-0005 |
| 3 | ~~the lint job installs an unpinned ruff~~ | **closed** - `grep -n '"ruff' pyproject.toml` prints `51:  "ruff>=0.9,<0.18",`; `grep -n "pip install -e '\.\[dev\]'" .github/workflows/ci.yml` prints `151`, `239`, `398`, `621` and `653`, so the lint job resolves ruff from the pinned dev extra | `release-engineer` T-0002 |
| 4 | `required_approving_review_count=0` on `main` (measured 2026-11-17 with `gh api repos/Nidvue/Teamwork/branches/main/protection --jq '.required_pull_request_reviews.required_approving_review_count'` -> `0`); the policy asks for one non-author approval and a host PR is now mergeable with none. Setting it back is a forge governance event, not a release-lane edit | **open** - needs a forge governance event, not a code edit | `ceo` (attention filed by `release-engineer` T-0004) |

### Closed: R2 was red off the release tag

Not current drift any more - the intake that followed the newest tag moved
`src/teamwork/version.py` ahead of it again, so `R2` reports `ok` on a branch. The measurement is kept because the
failure mode recurs at every release: a release that tags the tip of `main` closes the
"unreleased window" `R2` assumes, and the next branch commit is then red on a required
check. The next release must bump the version before it tags, or every lane after that tag
pays this again.

Measured 2026-10-28, while HEAD's version still equalled the newest tag - a worktree of
untouched `main` plus one **empty** commit, no file changed:

<!-- release-consistency: illustrative -->
```
python scripts/check_release_consistency.py --offline
-> R2 DRIFT HEAD version 1.3.0 is not greater than tag v1.3.0
-> # release consistency: 1 problem(s)
```

`R2` compares HEAD against `A - O` (11.2.2), so once the version equals the newest tag the
set is never empty off the tag: the gate was structurally red until a version bump, not
red because of a code change. The same probe on the tag itself was 0 problems. Owner of
the rule and the checker: `architect` and `developer` (T-0005); the release-order policy is
the CEO's.

The three forge drifts this table used to carry - the two matrix lanes that ran without
blocking, the unprotected `v*` tag and the CodeQL/SHA-pinning pair - are closed by `ceo`
T-0010 and measured in section 4 above, not restated here. Items 1-2 are not changed by
this document: a branch-protection change is a forge governance event and belongs to the
CEO. Item 3 is this lane's own file and is scheduled, not silently reverted.

## Scheduled CI audit (M50)

Owner: Release Engineer. Workflow: `.github/workflows/ci-audit.yml`.

| field | value |
|---|---|
| trigger | `schedule` weekly Monday 06:00 UTC; `workflow_dispatch` with `days` (default 90) |
| scope | the last `days` of GitHub Actions runs for `Nidvue/Teamwork`: every job, its log, and the commit, tag and release metadata the taxonomy needs |
| permissions | `actions: read`, `contents: read`; no write scope, no stored secret |
| report | the job summary plus the `ci-audit` artefact (`ci-audit.json`, `ci-audit.md`); locally `python scripts/ci_history.py --input gh --json ci-audit.json --md ci-audit.md` |
| exit | 0 on findings and on a clean history; 2 when the audit cannot read the history |
| stop condition | stop and route to the Release Engineer when the run is red; stop the loop when a class has an owner, a task id and a fix or a recorded acceptance |

A red run is a broken audit, not a bad history: the tool exits 2 only when it
cannot read the API, the token scope or the repository, so repair the audit
before reading its tables. `--fail-on-unknown` stays off so a new failure shape
is reported as `unknown` instead of failing the run that discovered it.

### Pending-release window

The same workflow fails when a release tag has no post-tag bump. The step runs
`python scripts/check_release_consistency.py --offline --json` on the default
branch: `PENDING` inside `PENDING_RELEASE_MAX_DAYS` (7) exits 0; past the window
the gate reports `DRIFT` and the step exits non-zero, writing the R2 detail to
the job summary with an `::error` annotation that names the tag, version and age.
This is the schedule T-0012's mechanism (b) needed: a push or tag runs the gate
only when someone pushes, so an idle repository would otherwise stay pending
forever. The check is read-only - `contents: read` and `actions: read`, no task
or issue creation, no stored secret. Stop condition: a red pending-release step
routes to the Release Engineer, who files the bump and re-runs; the window
closes when `version.py` is the next patch above the tag.

### How a class becomes a task

The report is read-only; it creates no issue and holds no write token. For each
class in `ci-audit.md`:

1. the class row names the owning role from the taxonomy table in
   `docs/Team/Architecture.md` section 27;
2. the Release Engineer files one task with `teamwork.py task add` carrying the
   run id, the failing job, the revision and the class - one task per class, not
   per run;
3. a duplicate class is the same task; the next report cites it rather than
   filing again.

## CI failure classes (2026-11-04)

Three `main` runs failed in a row after M18. They are two classes, and only one of
them is code.

| run | revision | failing jobs | failure | class |
|---|---|---|---|---|
| 41836583720 | `b88ebcba459a4bbf1afb7f47eb03f9213f85ea1f` (P-0073) | 11 `test (...)` lanes | `tests/integration/test_makefile_flow.py::test_lint_reports_a_real_style_error_and_goes_green_when_it_is_removed`: `can't open file '.../LintTree/scripts/check_comments.py'` - `lint` resolved the checker against the caller's working directory | code, fixed by `32c39cc32a0673d1bd481b9cd3f9f5b1a9ff7fd2` |
| 41845054809 | `32c39cc32a0673d1bd481b9cd3f9f5b1a9ff7fd2` (P-0074) | 11 `test (...)` lanes | `tests/unit/test_makefile_contracts.py::test_every_gate_command_ci_runs_has_a_makefile_target`: `AssertionError: assert [('check_comments.py',)] == []` - the cwd-safe `$(dir $(abspath ...))` made the gate invisible to the parity parser | code, fixed by `9117cf035778299615b5d44a20fda3d625ab8068` |
| 41854143232 | `9117cf035778299615b5d44a20fda3d625ab8068` (P-0075) | `test (macos-latest / py3.9)`, job `126728283476` | no runner was ever assigned: `steps: []`, `runner_name` empty, annotation "The job was not acquired by Runner of type hosted even after multiple attempts". The other 18 jobs passed. | infrastructure, re-run |

The two code failures are one contract with two edges: the checker must resolve
from the Makefile's directory *and* stay a literal gate the parity test can see.
`9117cf035778299615b5d44a20fda3d625ab8068` holds both with one `HERE := $(dir $(abspath ...))` definition; `make lint`
there exits 0 (250 files already formatted, 170 files with 0 explanatory commentary).

The infrastructure cell was re-run, not suppressed: `gh run rerun 41854143232
--failed` -> attempt 4. The run reports `conclusion=success` with 19/19 jobs
`success` on `9117cf035778299615b5d44a20fda3d625ab8068`, including `test (macos-latest / py3.9)` job `126814976876`
(24m54s wall clock against the original attempt's 15m37s). Measured with `gh run
view 41854143232 --json status,conclusion,attempt,jobs`.

A third class rides the two code-failure runs and is not fixed by the lint
change: `test_every_deterministic_state_matches_a_real_run` hit
`PROOF_TIMEOUT_SECONDS = 900` on `windows-latest` py3.9/py3.11 (job
`126626380517`: `subprocess.TimeoutExpired ... timed out after 900 seconds`),
while the same lanes pass at `9117cf035778299615b5d44a20fda3d625ab8068`. The CI privacy job takes 14m24s on a
cold runner and the proof re-runs its history scan, so the budget is thin, not
the proof. Filed: `developer` T-0002 - raise or platform-scale the budget, never
exempt the row.

## Runner incident: starved macOS job (2026-12-08)

Run `48175559083` on `634dc00f2a43cd24927bb235af0b4f2cfb660b43` (attempt 1)
failed as a whole while every other lane passed. The only red cell is
`test (macos-latest / py3.13)`: `conclusion=cancelled` after 15m28s
(`22:22:10Z` -> `22:37:38Z`), `steps: []` and `runner_name` empty. The
check-run annotation is
"The job was not acquired by Runner of type hosted even after multiple attempts",
with the notice "Due to capacity constraints, jobs targeting macOS arm64 runners
may experience longer queue times." No test ran, so this is runner starvation,
not a code defect - the same class as the 2026-11-04 `macos-latest / py3.9`
cell above.

The fix is a re-run of the failed cell, not a suppressed gate:
`gh run rerun 48175559083 --failed` -> attempt 2. The 26 other jobs are left
alone; they already passed on this revision. Measure the split with
`gh run view 48175559083 --attempt 1 --json jobs --jq
'{total: (.jobs | length), conclusions: ([.jobs[].conclusion] | group_by(.) |
map({(.[0]): length}) | add)}'`: attempt 1 is 27 jobs, 26 `success` and 1
`cancelled`. Attempt 2 is `conclusion=success` with 27/27 jobs `success`.
Measured with `gh run view 48175559083 --json status,conclusion,attempt,jobs`.

## Release assets: one manifest, one name

A published Release carries exactly **one** asset per name. The build job writes
one manifest, `dist/SHA256SUMS`, extended over every asset it publishes, and the
`files:`, `subject-path:` and `path:` lists all draw from it - never a second
file with the same basename.

| asset | written by | published as |
|---|---|---|
| `teamwork_agents-<version>.tar.gz`, `…-py3-none-any.whl` | `scripts/verify_release.py` (`python -m build`) | `dist/*` |
| `SHA256SUMS` | the last step of the `build` job, over the two artefacts and both SBOMs | `dist/*` (it lives in `dist/` and nowhere else) |
| `sbom.cyclonedx.json`, `sbom.spdx.json` | `anchore/sbom-action` | their own `path:` entries at the repository root |

The manifest lists bare asset names, because the Release flattens the asset set:
a user who downloaded everything into one directory runs `sha256sum -c SHA256SUMS`.

Measured defect this rule closes - tag `v1.3.0`, on the Release run that
`gh run list --workflow Release --json attempt,headBranch,headSha -L 3` names (the id
belongs in that command's output, not in this page): `verify_release.py`
wrote `dist/SHA256SUMS` **and** a later shell step wrote a root-level `SHA256SUMS`,
so `files: dist/* + SHA256SUMS` resolved two assets with one name. The action
uploaded it once and then failed with
`Not Found - releases/assets#update-a-release-asset`, leaving the release a draft
until the failed job was re-run. `v1.2.1` hit the same error and continued with
`Matching asset is present after refresh`; `v1.3.0` turned it into a hard failure.
The manifest step now also refuses a non-file entry in `dist/` (a directory there
would be swept into `dist/*`) and any duplicated asset name before the upload
starts.

Read the current asset set, never a count:

```sh
# the three lists that must agree, from the workflow itself
grep -n -A4 'path:\|subject-path:\|files:' .github/workflows/release.yml
```

## Publishing to npm

The `npm` job in `.github/workflows/release.yml` publishes the pi package from the
same tagged revision as the wheel. It is a release step like the GitHub Release:
this lane builds and verifies it, the pipeline publishes it, and the credential is
the operator's.

| fact | value | where |
| --- | --- | --- |
| package | `@nidvue/teamwork` | `scripts/build_pi_package.py` (`NAME`) |
| version | `__version__` in `src/teamwork/version.py` - one source | read by the `resolve` step and by the bundle build |
| bundle | `python3 scripts/build_pi_package.py` -> `dist/@nidvue/teamwork` (`dist/` is the script's default output) | the `npm` job |
| publish | `npm publish --access public --provenance` inside that directory | the `npm` job |
| credential | npm Trusted Publishing over OIDC (`id-token: write`); `secrets.NPM_TOKEN`, when that secret exists, is written into an explicit npm userconfig and removed from every child's environment | the `npm` job |
| proof | `npm view @nidvue/teamwork@<v> version dist.integrity gitHead` must name the tag's version and the tagged commit | the last `npm` step |

`--out dist` is the same directory - `dist/` is the script's default - and it is the
form the script's own docstring documents. The workflow omits it because a workflow may
only pass a flag the target script's `--help` lists
(`tests/integration/test_ci_release_flow.py::test_every_flag_a_workflow_passes_a_script_is_documented`),
and `scripts/build_pi_package.py` documents `--out` only in its module docstring, not in
`--help`. Filed as `developer` T-0018 for the script's owner; until then the
workflow uses the default rather than a gate the flag would fail.

Two version floors, both pinned and both cited where they are pinned:

- **npm CLI >= 11.5.1** - "Trusted publishing requires npm CLI version 11.5.1 or later
  and Node version 22.14.0 or higher."
  ([Trusted publishing for npm packages](https://docs.npmjs.com/trusted-publishers/) -
  accessed 2026-10-28). The job installs `npm@11.5.1` explicitly and fails if
  `npm --version` is not that string; an unpinned `npm install -g npm` is the same
  drift that would make a required check run a different linter tomorrow.
- **Node >= 22.14.0** - `actions/setup-node` asks for `node-version: "22.14.0"` with
  `registry-url: https://registry.npmjs.org` and `package-manager-cache: false` (a
  publish job holding `id-token: write` must not restore an npm cache).

Mechanics that are easy to get wrong:

- **The project `.npmrc` does not apply.** `npm publish` runs in the built bundle, so
  npm reads `dist/@nidvue/teamwork/.npmrc` (absent) rather than the checkout's. The
  publish step therefore writes an explicit userconfig: with an `_authToken` line when
  `NPM_TOKEN` exists, and with **no** `_authToken` line at all otherwise, so npm falls
  through to the OIDC exchange that `id-token: write` enables.
- **That userconfig is written with `open(..., newline="\n")`, never
  `Path.write_text(..., newline=...)`.** The keyword exists from Python 3.10 and the
  3.11 floor allows it, so this is now a style choice rather than a compatibility
  requirement: the helper pins the encoding and the newline in one visible place.
  History: `tests/integration/test_release_workflow_flow.py` executes the shipped
  block under every interpreter in the CI matrix, and CI run 40728749217 failed the
  then-py3.9 cells on `TypeError: write_text() got an unexpected keyword argument
  'newline'`. The 3.9-era scan of workflow heredocs was retired with T-0009; the
  detector remains tested, so a future floor drop can re-enable it.
- **The token reaches the npm child only through that file.** The step does read the
  secret into its own process (`NPM_TOKEN` in its `env:`), but the child environment is
  built as `dict(os.environ)` and then has `NPM_TOKEN` **and** `NODE_AUTH_TOKEN` removed
  before the first `npm` call, so no npm child - and no lifecycle script it runs - has
  the value in its environment; it is only in the userconfig file, which npm reads for
  auth. `tests/integration/test_release_workflow_flow.py` executes the shipped block with
  a fake npm and fails if either name is in what the child receives.
- **A re-run converges.** If the version is already on the registry the publish step
  prints that and exits 0 instead of failing; the verification step then proves the
  published tarball. Nothing here is `continue-on-error` and nothing is `|| true`.
- **It fails loudly.** An unauthenticated or unauthorised publish is a red run whose
  `::error::` line names both ways to authorise it. A release that cannot publish is
  never a green skip.

### The dispatch path (backfill)

`workflow_dispatch` takes one input, `tag`, and publishes an **existing**
`vX.Y.Z` tag. It never creates, moves or re-points a tag, and it refuses, with exit 2
and a named reason, a tag that

1. is not of the form `vX.Y.Z`,
2. does not exist in the checkout,
3. is not an ancestor of `origin/main` (or `main`) - only a revision that is already
   released may be published, and
4. disagrees with `src/teamwork/version.py`.

The resolved tag is a job output, and every checkout in the file uses the same ref
expression, so a dispatch publishes the tag rather than the default branch it was
dispatched from. The GitHub Release job is limited to a tag push: on a backfill the
Release already exists. Dispatch needs the workflow file to be on the default branch
([workflow syntax](https://docs.github.com/en/actions/using-workflows/workflow-syntax-for-github-actions#onworkflow_dispatch)
- accessed 2026-10-28).

### What is UNVERIFIED, and the operator step

Publishing is an external action the CEO owns: this lane builds and verifies, the
pipeline publishes, and the credential is the operator's. The first real tag run
answered the two open questions instead of assuming them.

| fact | measured on `v1.4.3` (run `41236799362`) | state |
| --- | --- | --- |
| trusted publisher | `publish @nidvue/teamwork to npm` failed in 19 s with `npm error code ENEEDAUTH` / `need auth`, and `gh secret list` prints nothing - neither credential path exists | **blocked**, operator step below |
| GitHub Release | published with 5 assets (wheel, sdist, `SHA256SUMS`, CycloneDX and SPDX SBOMs); `sha256sum -c` of the downloaded wheel against the downloaded `SHA256SUMS` -> `OK` | published |
| npm registry | `npm view @nidvue/teamwork versions dist-tags` reports published versions whose `dist-tags.latest` is older than the tagged revision, so the tagged revision is not on the registry | **not published** |
| `gitHead` and the attestation | both are produced by the publish itself, so neither exists yet for `1.4.3` | `UNVERIFIED` |

The workflow is not the cause: `release.yml` carries `id-token: write`, pins Node
22.14.0 and npm 11.5.1, and passes `--provenance`; `ENEEDAUTH` means npm never had a
credential to exchange. **Operator / CEO step**, either one:

1. npmjs.com -> `@nidvue/teamwork` -> Settings -> Trusted Publisher -> GitHub
   Actions, organization `Nidvue`, repository `Teamwork`, workflow filename
   `release.yml`; or
2. a repository secret named `NPM_TOKEN` holding an npm automation token.

Then re-run only the failed job (`gh run rerun 41236799362 --failed`) or dispatch the
backfill for the existing tag. A re-run converges: a version already on the registry
is printed and the step exits 0. The red run stays red on purpose - a release that
cannot publish is never a green skip.

## Deploy

- Environments: none for the package. The artefact is a Python package; the
  "deployment" is a GitHub Release. `teamwork-agents` is **not on PyPI** (measured:
  `https://pypi.org/pypi/teamwork-agents/json` -> `404`, `pip index versions
  teamwork-agents` -> `No matching distribution found`), so the release asset is the
  only install source for the *Python package* and a user needs no index at all:
  `pip install https://github.com/Nidvue/Teamwork/releases/download/<tag>/teamwork_agents-<version>-py3-none-any.whl`.
  The pi package is the one thing that does have an index: `@nidvue/teamwork` on npm
  ([Publishing to npm](#publishing-to-npm)).
- Order of operations: `main` green -> push `main` -> CI green on that SHA ->
  CEO tags `v<version>` -> the Release workflow asserts the tag equals
  `src/teamwork/version.py`, re-runs the tests, builds sdist+wheel, extends the one
  `SHA256SUMS` over the artefacts and both SBOMs, **attests** build provenance,
  publishes the GitHub Release (asset set: [Release assets](#release-assets-one-manifest-one-name)),
  and publishes `@nidvue/teamwork` to npm from the same revision
  ([Publishing to npm](#publishing-to-npm)).
  It does not sign: provenance is the sigstore attestation, verified with
  `gh attestation verify <file> --repo Nidvue/Teamwork` (measured on the published
  `v1.1.0` wheel -> pass, workflow ref `release.yml@refs/tags/v1.1.0`). History
  rewrites are not part of the flow; the pre-release privacy rewrite already happened
  before the first public tag.
- Configuration and secrets *mechanism* (never values): the only publish credential is
  npm Trusted Publishing over OIDC (`id-token: write`), with a repository secret
  `NPM_TOKEN` as the fallback; there is no PyPI job and no long-lived token in the
  repository or the tree. See
  [Publishing to npm](#publishing-to-npm). Only the
  operator's local `gh` credential pushes.

## Rollback

- Reverting a user to an earlier version needs no index: install the asset of the
  tag you want. List the tags first - never copy a literal from this page, a released
  tag cannot be re-pointed:
  `git tag -l --sort=-v:refname` -> newest first; `git tag -l --sort=-v:refname | sed -n 2p`
  is the previous one. Then
  `pip install https://github.com/Nidvue/Teamwork/releases/download/<tag>/teamwork_agents-${tag#v}-py3-none-any.whl`.
- Drill (measured 2026-10-20), the recorded rollback transcript:

  <!-- release-consistency: illustrative -->
  ```
  previous tag `v1.0.2` -> wheel installed into a clean
  venv -> `teamwork --version` `teamwork 1.0.2`, `teamwork selftest: 5/5 checks
  passed`
  ```

  Rolling *back* is therefore one command and needs no checkout.
- To retract a bad release: `gh release delete <tag> --yes`, then re-tag after the fix
  (`git tag -d <tag> && git push origin :<tag>`). Deleting a GitHub Release does not
  delete the git tag; both must be handled. Moving or re-pointing a *published* tag is
  a red line - publish a new patch version instead.
- What is *not* reversible: a force-push to `main` rewrites history for anyone who
  already cloned. The privacy rewrite is therefore done **before** the first public
  announcement and before any external clone exists.
- Last release drill: `python3 scripts/verify_release.py` at head `abd6df42ac5e67662cc7746d3b7066ea0b8936bd` ->
  `verify_release: OK - release verified`, `wrote dist/SHA256SUMS`, 5.7 s (build
  sdist+wheel, every bundled skill file present in both, no ungated `Requires-Dist`,
  clean-venv install, `--version`, `selftest`, the full gate loop to `STOP`, and
  `init`). The CI `build` job runs the same command on every push, and the Release
  workflow runs it on every tag.

## The docs site is a release artefact

`.github/workflows/docs.yml` builds and deploys the Pages site on a push to `main`
**and on a `v*` tag push**: a release rebuilds and deploys the site from the tagged
revision, and a later prose push to `main` deploys `main`'s content again, so the
deployed site shows whichever of the two ran last.

| fact | value | how it was established |
|---|---|---|
| trigger | `on.push: {branches: [main], tags: ["v*"], paths: [...]}` | the file |
| path filters vs tags | **not evaluated for a tag push**: "Path filters are not evaluated for pushes of tags." | [Workflow syntax for GitHub Actions](https://docs.github.com/en/actions/using-workflows/workflow-syntax-for-github-actions#onpushpull_requestpull_request_targetpathspaths-ignore) - accessed 2026-10-28 |
| deploy guard | `github.ref == 'refs/heads/main' \|\| startsWith(github.ref, 'refs/tags/v')`, used by the job *and* by the Pages artifact upload | the file |
| Pages environment policy | `main` `type=branch` and `v*` `type=tag` | `gh api repos/Nidvue/Teamwork/environments/github-pages/deployment-branch-policies`, measured by the CEO on 2026-10-28 |

Consequences worth knowing before the next release:

- The `paths:` list is a **branch-push** filter. A tag push ignores it, which is what
  makes the release deploy possible at all; a tag trigger that relied on a path would
  never fire. The prose-set contract with `ci.yml`'s `scope` job is therefore about
  `main` pushes only, and is unchanged.
- The Pages deploy is gated by the `github-pages` environment, and an environment
  deployment-branch policy is **not** changed by this lane. The `v*` tag entry is a forge
  setting the CEO owns; if it were removed, the release run would fail at the deploy
  step, not silently skip. Re-read the policy with the command in the table above
  before blaming the workflow.
- Release order: `main` green -> tag -> `release.yml` publishes the artefacts -> the
  Docs run on the same tag rebuilds and deploys the site from that revision. The site
  is **not** pinned to a tag: the `main` trigger and the `main` deploy guard are both
  live, and the concurrency group is per-ref (`group: pages-${{ github.ref }}`), so a
  later `main` run redeploys the site from `main` - a documentation fix on `main`
  reaches the site with no tag at all. If the deployed site must match the released
  revision, either put the documentation fix in the tag (a patch release) or drop the
  `main` deploy path so that only tags deploy.

## v1.8.2 certification (2026-12-09)

Certified revision `74b27418`, the commit behind annotated tag `v1.8.2` (tag object
`6e92f838`). It was `origin/main` when the tag was cut; `main` has advanced since
(`f0d0b71a`) and the tag still points at `74b27418`. Local gates ran in the main checkout with
`TEAMWORK_AGENT` and `PYTHONPATH` cleared:

| Command | Result at `74b27418` |
|---|---|
| `ruff check .` | All checks passed |
| `ruff format --check .` | 578 files already formatted |
| `mypy src/teamwork` | no issues in 89 source files |
| `pytest tests/unit/test_p20_image.py tests/unit/test_ci_contracts.py tests/integration/test_ci_release_flow.py tests/acceptance/test_acceptance_ci_contracts.py tests/acceptance/test_acceptance_release_workflow.py -q` | 119 passed, 1 skipped |

The skip is `tests/integration/test_ci_release_flow.py:498`: the Makefile target
needs `pip`, which this host does not have in the venv. CI installs the dev extra,
so the case runs there; it is not suppressed.

CI on the merge SHA `74b27418`:

| Run | Id | Result |
|---|---|---|
| CI | 48290689594 | success, 27/27 jobs, `test (macos-latest / py3.13)` success |
| Docs | 48290689590 | success |
| CodeQL | 48290690076 | success |

Runs triggered by tag `v1.8.2` on head `74b27418`:

| Run | Id | Result |
|---|---|---|
| Release | 48293293931 | success, 5/5 jobs |
| ghcr | 48293293735 | success |
| Docs | 48293293722 | success |

Release 48293293931 published a non-draft GitHub Release with `teamwork_agents-1.8.2-py3-none-any.whl`,
`teamwork_agents-1.8.2.tar.gz`, `sbom.cyclonedx.json`, `sbom.spdx.json` and
`SHA256SUMS`, and published `@nidvue/teamwork@1.8.2` to npm (confirmed by <!-- release-consistency: illustrative -->
`npm view @nidvue/teamwork version` -> `1.8.2`). <!-- release-consistency: illustrative -->

ghcr 48293293735 pushed `ghcr.io/nidvue/teamwork:v1.8.2` and <!-- release-consistency: illustrative -->
`ghcr.io/nidvue/teamwork:latest` at digest
`sha256:8fabb98e56ab6ccfda9ea33ed10068260f104ae29cd08baa7b7628a133bdc8d8`.
The image tag carries the `v` prefix because the workflow uses
`${{ github.ref_name }}`; no bare `1.8.2` tag is published. Anonymous
`docker manifest inspect` returns 401 (private package), so the tags are proven by
the push step log, which names both tags, and by the digest it wrote.

The published name is `ghcr.io/nidvue/teamwork:v1.8.2`, from the `v*` tag convention, <!-- release-consistency: illustrative -->
not the bare `ghcr.io/nidvue/teamwork:1.8.2` the task acceptance spells. The CEO ruled <!-- release-consistency: illustrative -->
([D-20261209-CEO-3](Decisions.md)) that `:v1.8.2` is the intended artifact: the bare <!-- release-consistency: illustrative -->
`1.8.2` named the version, not a tag, and no retag or republish is needed. This section <!-- release-consistency: illustrative -->
certifies the tag that exists and does not assert the bare name was published.

## Observability

- Metrics: CI status on the default branch, release asset presence, `gh run list`
  conclusions, open issues and PRs, `teamwork code-scanning`.
- Alerts and their thresholds - read each from its file, never from this page:
  - a red CI run on `main`, on the SHA that is deployed, is a release blocker;
  - coverage below the floor in `.github/workflows/ci.yml` (`--cov-fail-under=55`,
    mirrored by `fail_under = 55` in `pyproject.toml`) fails the `test` job;
  - an open `error`/`critical`/`high` code-scanning alert is a red gate and is filed
    to the role that owns the file;
  - a test that collects as an *error*, or a skipped test whose reason is not one of
    the two known ones (console script not installed; gitignored team tree absent),
    is the regression signal - a collection census is deliberately not quoted, because
    a count in a document is stale before the document is committed.
- Runbooks: this file; [Project](Project.md) for the acceptance criteria;
  [Architecture](Architecture.md) for the interface contract.

## Sources

- [Packaging Python projects - PyPA](https://packaging.python.org/en/latest/tutorials/packaging-projects/) - accessed 2026-10-17
- [GitHub Actions: building and testing Python](https://docs.github.com/en/actions/automating-builds-and-tests/building-and-testing-python) - accessed 2026-10-17
- [Trusted publishing for PyPI](https://docs.pypi.org/trusted-publishers/) - accessed 2026-10-17
