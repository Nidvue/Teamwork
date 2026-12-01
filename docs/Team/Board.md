# BOARD - live status

Owner: Project Manager. Machine view: `teamwork.py board`. This file is the human
summary plus the blocker list.

Related: [Project](Project.md) · [Plan](Plan.md) · [Architecture](Architecture.md) · [Decisions](Decisions.md) · [Research](Research.md) · [Design](Design.md) · [Risks](Risks.md) · [Costs](Costs.md) · [Release](Release.md) · [Archive](Archive.md)

## Snapshot

- Milestone: M12 (release parity: GitHub, npm, Pages) is the engagement that is
  live - intake in [Project](Project.md) M12, scope and rows in [Plan](Plan.md)
  M12, exit condition AC-22 and AC-23 verified by a role other than the author on
  the merged revision. M11 (solid review and tree truth) is still open behind it
  and its rows are in the same table below; M10 (release truth on every OS) and
  M9 (release truth) are closed. Live state is read with `teamwork.py board` and
  `teamwork.py task list <role>`; the rows of this board are rendered from those
  queues and are a human summary of the same records.
- Tree census (project-manager T-0001): 214 tracked files classified, 206 live,
  2 superseded-in-part records, 0 duplicates, 6 unreferenced in-tree and kept
  with a written reason, 0 deleted - see [Plan](Plan.md) M11.
- Release state, each fact read by its own command - no value is pinned here,
  because every one of them moves:
  - npm `latest`: `npm view @nidvue/teamwork dist-tags`
  - newest git tag: `git tag -l --sort=-v:refname | head -1`
  - version on `main`: `grep __version__ src/teamwork/version.py`
  - the published version that has no tag: `cat release-exceptions.json`
- Release parity (M12), each fact read by its own command and none of it pinned:
  - whether a tag publishes to npm: the `on:` block of
    `.github/workflows/release.yml` and `grep -c 'npm publish' .github/workflows/release.yml`
  - whether a tag rebuilds the site: the `on:` block of `.github/workflows/docs.yml`
    and the `github-pages` environment's deployment branch policies
    (`gh api repos/Nidvue/Teamwork/environments/github-pages/deployment-branch-policies`)
  - the two rows the M12 exit clause names, whose state this line must not quote:
    release-engineer T-0012 and release-engineer T-0011, read with
    `teamwork.py task list release-engineer`
  - the row that closes AC-22's evidence, and what it waits on: release-engineer
    T-0015, which is listed in the Blocked table below with the action that closes it
- Local gate: `pytest -q` on this branch head -> all pass; the count is read from
  that run and never pinned here, because every commit that adds a test changes it.
  A test that needs a tool the host lacks skips with a stated reason instead of
  failing or passing silently: the guard is `tests/tooling.py` (`require_tool`,
  `GUARDED_TOOLS`) and `tests/unit/test_tool_guards.py` pins it, including that no
  test runs a guarded tool without it - the same pair
  [Architecture](Architecture.md) names. The console-script acceptance test is
  covered by `scripts/verify_release.py`.
- Privacy: `privacy_scan.py --tree --history --allow .github/privacy-allow.txt`
  -> PASS, 0 findings; the shipped gate passes that allow file (`Makefile`,
  `ci.yml`, `docs.yml`). Without `--allow` the scan reports findings in exactly two
  path families - the pi install tree (`agent-config`) and one operator user name
  (`home-path`) - and no credential rule fires. The no-allow count is read from the
  run and never pinned: most of those hits are the justification text that documents
  the exemption, so the commit that documents the count raises it.
  `tests/unit/test_privacy_scan.py` pins every entry as one fully escaped literal,
  rejects a wildcard or a sibling name, and proves a credential on an exempted line
  is still reported. The alternatives (rewriting
  unpublished history, deleting a real reviewer finding) were refused in
  D-20261019-CEO-15: a user name or an install path is not a credential, and a
  credential quoted on the same line is still reported.
- Links: `teamwork.py links` -> 0 problems
- Gate: `teamwork.py loop` -> CONTINUE while any task branch is unmerged, and
  STOP only after the last review lands; `teamwork.py audit` lists one entry per
  open gate and its count moves with each review round, so it is read, not quoted.
  The closing export `docs/Team/AuditManifest.json` is committed with this pass
  and names the revision it was exported from, so it verifies at that head
- Remote: `origin/main` is behind the local merges until the Release Engineer
  pushes the reviewed revision; CI on the pushed SHA is the certification step.

- pi packaging: [Pi-Packaging](Pi-Packaging.md)


## Live queues - M11 and M12 (rendered)

One queue per role carries both open milestones: M11 (solid review and tree truth)
is described in [Plan](Plan.md) M11 and M12 (release parity: GitHub, npm, Pages) in
[Plan](Plan.md) M12. This table is rendered from
`Roles/*/TaskQueue.md` at the commit that carries it, so it is the queues' state
and not an opinion about it; read the same cells with
`teamwork.py task list <role>`, and the PR and merged revision with
`teamwork.py pr list`. Task ids are allocated per role queue, so the same id
under two roles is two tasks.

| role | id | area | state | pr | merged revision |
|---|---|---|---|---|---|
| architect | T-0001 | archive | done | P-0030 | 1c298fc2 |
| architect | T-0002 | archive | done | P-0031 | 7046e11c |
| architect | T-0003 | archive | done | P-0033 | b867a0fd |
| architect | T-0004 | architecture | done | P-0105 | f3c6b8aa |
| architect | T-0005 | architecture | done | P-0111 | ea770a6a |
| architect | T-0006 | architecture | done | P-0119 | b7fddb7f |
| architect | T-0007 | architecture | done | P-0124 | f88b65d3 |
| architect | T-0008 | architecture | done | P-0127 | c41aec87 |
| architect | T-0009 | architecture | done | P-0128 | d15fdfd8 |
| architect | T-0010 | architecture | done | P-0133 | 5620a839 |
| architect | T-0011 | architecture | done | P-0137 | aebdcff2 |
| architect | T-0012 | architecture | done | P-0141 | 964696ed |
| architect | T-0013 | config | done | P-0145 | 8902011f |
| ceo | T-0001 | records | done | P-0001 | 070513da |
| ceo | T-0002 | gate | done | P-0002 | b6d7240f |
| ceo | T-0003 | widget | done | P-0004 | a5064c31 |
| ceo | T-0004 | gate | done | P-0003 | 9a42ac63 |
| ceo | T-0005 | review | done | P-0005 | 37e42174 |
| ceo | T-0006 | privacy | done | P-0006 | 7bf336f5 |
| ceo | T-0007 | skill | done | P-0007 | 94447969 |
| ceo | T-0008 | records | done | P-0008 | 689b120b14879e3ca850c4c8aa95e58e0ab50f75 |
| ceo | T-0009 | records | done | P-0009 | a6bd1f6c |
| ceo | T-0010 | bus | done | P-0010 | 9c3acd36 |
| ceo | T-0011 | engine | done | P-0013 | 1d069dda |
| ceo | T-0012 | bus | done | P-0016 | 05016a59 |
| ceo | T-0013 | skill | done | P-0015 | 797deb89 |
| ceo | T-0014 | - | done | - | - |
| ceo | T-0015 | - | done | - | - |
| ceo | T-0016 | - | done | - | - |
| ceo | T-0017 | - | done | - | - |
| ceo | T-0018 | m32 | done | P-0025 | 14e11339 |
| ceo | T-0019 | audit | done | P-0036 | 4547b16f |
| ceo | T-0020 | m33 | done | P-0037 | 81c7fec3 |
| ceo | T-0021 | m33 | done | P-0041 | 1205f1b1 |
| ceo | T-0022 | audit | done | P-0043 | 0d38347e |
| ceo | T-0023 | m34 | done | P-0044 | a4f80fa9 |
| ceo | T-0024 | audit | done | P-0049 | a8c7b80a |
| ceo | T-0025 | m35 | done | P-0050 | 3335beff |
| ceo | T-0026 | audit | done | P-0053 | 81988a25 |
| ceo | T-0027 | m36 | done | P-0054 | 54a2e0d9 |
| ceo | T-0028 | audit | done | P-0057 | d7d3c662 |
| ceo | T-0029 | m37 | done | P-0058 | cd00c0fa |
| ceo | T-0030 | audit | done | P-0061 | a7178ff5 |
| ceo | T-0031 | m38 | done | P-0062 | b02d2713 |
| ceo | T-0032 | audit | done | P-0066 | f8d4d86e |
| ceo | T-0033 | m39 | done | P-0067 | 13dd407d |
| ceo | T-0034 | audit | done | P-0070 | f512aeae |
| ceo | T-0035 | m40 | done | P-0071 | 39bb880c |
| ceo | T-0036 | audit | done | P-0083 | 7002e3f3 |
| ceo | T-0037 | m44 | done | P-0088 | 05db8c9a |
| ceo | T-0038 | history | done | P-0099 | e10c6d4152c0d794e12c5090320223cb3f161432 |
| ceo | T-0039 | records | done | P-0100 | 2a4e5d66 |
| ceo | T-0040 | audit | done | P-0101 | bddbfe61 |
| ceo | T-0041 | records | done | P-0102 | 0e06b6a2 |
| ceo | T-0042 | audit | done | P-0104 | f2afd391 |
| ceo | T-0043 | audit | done | P-0118 | d7f6052c |
| ceo | T-0044 | - | done | - | - |
| ceo | T-0045 | audit | done | P-0136 | cb6d3284 |
| ceo | T-0046 | audit | done | P-0144 | f9f057cc |
| ceo | T-0047 | records | done | P-0159 | ae8baff8 |
| ceo | T-0048 | research | done | P-0179 | 799f99f8 |
| ceo | T-0049 | records | done | P-0183 | 188ffd79 |
| ceo | T-0050 | records | done | P-0184 | cb0b76b2 |
| ceo | T-0051 | records | done | P-0186 | ec0b3b7d |
| designer | T-0001 | readme-map | done | P-0117 | ed4bd2b9 |
| developer | T-0001 | engine | done | P-0011 | df1ec6d1 |
| developer | T-0002 | records | done | P-0012 | ed809422 |
| developer | T-0003 | engine | done | P-0014 | 6dba0ef0 |
| developer | T-0004 | autostar | done | P-0017 | 2d6fcc9c |
| developer | T-0005 | duplication | done | P-0018 | 7a00ede8 |
| developer | T-0006 | autostar | done | P-0019 | 0abdcc31 |
| developer | T-0007 | autostar | done | P-0020 | a0e55a67 |
| developer | T-0008 | timeouts | done | P-0022 | 48f2996f |
| developer | T-0009 | ci | done | P-0021 | 56e29bd9 |
| developer | T-0010 | privacy | done | P-0023 | 1dcba7d1 |
| developer | T-0011 | gate | done | P-0024 | 49b6fb17 |
| developer | T-0012 | spdx | done | P-0027 | 90835f14 |
| developer | T-0013 | config | done | P-0028 | bf53504a |
| developer | T-0014 | engine | done | P-0029 | d01692c3 |
| developer | T-0015 | consistency | done | P-0032 | 04fb9992 |
| developer | T-0016 | portability | done | P-0035 | 8d734e14 |
| developer | T-0017 | autostar | done | P-0038 | 49ae6730 |
| developer | T-0018 | traceability | done | P-0039 | 0a713212 |
| developer | T-0019 | retrieval | done | P-0045 | 0ae9ff29 |
| developer | T-0020 | retrieval | done | P-0046 | 6bc6bf80 |
| developer | T-0021 | engine | done | P-0051 | 3513cab8 |
| developer | T-0022 | engine | done | P-0055 | bbf664f5 |
| developer | T-0023 | engine | done | P-0059 | 1c1df02b |
| developer | T-0024 | engine | done | P-0063 | 142200ee |
| developer | T-0025 | context | done | P-0065 | 1a2811a0 |
| developer | T-0026 | engine | done | P-0068 | 200d3da3 |
| developer | T-0027 | engine | done | P-0072 | 2d2f05f4 |
| developer | T-0028 | ci | done | P-0075 | 3e0c475c |
| developer | T-0029 | review | done | P-0076 | 9d3951c4 |
| developer | T-0030 | ci | done | P-0077 | 35b3a427 |
| developer | T-0031 | architecture | done | P-0078 | 4a50826c |
| developer | T-0032 | storage | done | P-0079 | 2c1726ef |
| developer | T-0033 | policy | done | P-0080 | 2c3b3e8a |
| developer | T-0034 | provenance | done | P-0081 | 7ca0a57d |
| developer | T-0035 | observability | done | P-0082 | 715ac68c |
| developer | T-0036 | observability | done | P-0084 | 19631e69 |
| developer | T-0037 | architecture | done | P-0085 | 3374e724 |
| developer | T-0038 | architecture | done | P-0086 | 1e676a19 |
| developer | T-0039 | provenance | done | P-0087 | 6186bb1d |
| developer | T-0040 | engine | done | P-0096 | 4b283ac1 |
| developer | T-0041 | architecture | done | P-0089 | 2b432eb0 |
| developer | T-0042 | observability | done | P-0090 | fd68f602 |
| developer | T-0043 | storage | done | P-0091 | fa42fb1b |
| developer | T-0044 | observability | done | P-0092 | c3360e0e |
| developer | T-0045 | observability | done | P-0093 | 67a56992 |
| developer | T-0046 | storage | done | P-0094 | 450d5ede |
| developer | T-0047 | observability | done | P-0095 | 19351498 |
| developer | T-0048 | privacy | done | P-0097 | a6826a30 |
| developer | T-0049 | serve | done | P-0106 | 02281156 |
| developer | T-0050 | storage | done | P-0109 | e0024646 |
| developer | T-0051 | sarif | done | P-0110 | 815f5e74 |
| developer | T-0052 | capabilities | done | P-0107 | 50c3f1d9 |
| developer | T-0053 | telemetry | done | P-0108 | 088889f1 |
| developer | T-0054 | enterprise | done | P-0115 | c6d03503 |
| developer | T-0055 | enterprise | done | P-0113 | 35d59123 |
| developer | T-0056 | capabilities | done | P-0114 | cf3a937f |
| developer | T-0057 | hygiene | done | P-0116 | 01bfb1ec |
| developer | T-0058 | forge | done | P-0123 | 8abb0612 |
| developer | T-0059 | cost-guard | done | P-0120 | 73bb9d41 |
| developer | T-0060 | config | done | P-0122 | f34dd123 |
| developer | T-0061 | ledger | done | P-0121 | fdba3e67 |
| developer | T-0062 | sandbox | done | P-0126 | e5e816af |
| developer | T-0063 | privacy | done | P-0125 | d4106534 |
| developer | T-0064 | engine | done | P-0131 | c02a4755 |
| developer | T-0065 | mcp | done | P-0129 | cbe71cfd |
| developer | T-0066 | daemon | done | P-0132 | fd667175 |
| developer | T-0067 | backends | done | P-0130 | 4cc4bc66 |
| developer | T-0068 | mcp | done | P-0135 | 072d4179 |
| developer | T-0069 | cli | done | P-0134 | 0b5a3e3c |
| developer | T-0070 | logging | done | P-0139 | 047f3ffd |
| developer | T-0071 | packaging | done | P-0138 | 929787ba |
| developer | T-0072 | operability | done | P-0142 | ff121339 |
| developer | T-0073 | release-docs | done | P-0140 | c9b12b1c |
| developer | T-0074 | cli | done | P-0143 | 78b3b110 |
| developer | T-0075 | resilience | done | P-0147 | 42fd822a |
| developer | T-0076 | observability | done | P-0148 | d17cddd9 |
| developer | T-0077 | flexibility | done | P-0149 | 3d245ca2 |
| developer | T-0078 | deploy | done | P-0150 | 961b7504 |
| developer | T-0079 | packaging | done | P-0152 | 5ec57b9c |
| developer | T-0080 | deploy | done | P-0154 | 118a9c18 |
| developer | T-0081 | records | done | P-0157 | fd11b545 |
| developer | T-0082 | records | done | P-0158 | e0942d2b |
| developer | T-0083 | commit-gate | done | P-0160 | 5256ee59 |
| developer | T-0084 | engine | done | P-0161 | 4701749a |
| developer | T-0085 | engine | done | P-0163 | dc171450 |
| developer | T-0086 | engine | done | P-0165 | 1bc40a32 |
| developer | T-0087 | commit-gate | done | P-0167 | 933a71f7 |
| developer | T-0088 | records | done | P-0170 | 09e41c9b |
| developer | T-0089 | identity | done | P-0172 | c22161c7 |
| developer | T-0090 | privacy | done | P-0173 | f6f1c4f5 |
| developer | T-0091 | identity | done | P-0174 | 8edc5581 |
| developer | T-0092 | identity | done | P-0175 | efa11603 |
| developer | T-0093 | records | done | P-0176 | cdadd0fc |
| developer | T-0094 | makefile | done | P-0177 | 3da4ff9a |
| developer | T-0095 | privacy | done | P-0178 | 8f1439a3 |
| developer | T-0096 | daemon | dropped | P-0180 | - |
| developer | T-0097 | - | doing | - | - |
| developer | T-0098 | area-guard | doing | P-0188 | - |
| developer | T-0099 | p20 | review | P-0190 | - |
| developer | T-0100 | observability | review | P-0191 | - |
| release-engineer | T-0001 | ci | done | P-0026 | 28c89e8d |
| release-engineer | T-0002 | - | dropped | - | - |
| release-engineer | T-0003 | build | done | P-0040 | 265b4f41 |
| release-engineer | T-0004 | deploy | done | P-0146 | defda6b6 |
| release-engineer | T-0005 | deploy | done | P-0153 | ae967d3c |
| release-engineer | T-0006 | deploy | done | P-0181 | 2c32f998 |
| release-engineer | T-0007 | - | todo | - | - |
| release-engineer | T-0008 | - | todo | - | - |
| reviewer | T-0001 | lanes | dropped | - | - |
| reviewer | T-0002 | lanes | dropped | - | - |
| reviewer | T-0003 | lanes | dropped | - | - |
| reviewer | T-0004 | lanes | dropped | - | - |
| reviewer | T-0005 | lanes | dropped | - | - |
| reviewer | T-0006 | lanes | dropped | - | - |
| reviewer | T-0007 | engine | done | - | - |
| security-auditor | T-0001 | privacy | done | P-0168 | 951eb8a2 |
| technical-writer | T-0001 | deployment | done | P-0155 | a6fad977 |
| tester | T-0001 | m32 | done | P-0034 | fdc65a8c |
| tester | T-0002 | m33 | done | P-0042 | d2a7bedc |
| tester | T-0003 | m34 | done | P-0047 | ddb9b0be |
| tester | T-0004 | m34 | done | P-0048 | 61ce788e |
| tester | T-0005 | m35 | done | P-0052 | 6d242354 |
| tester | T-0006 | m36 | done | P-0056 | 4e83f939 |
| tester | T-0007 | m37 | done | P-0060 | 723dd2c8 |
| tester | T-0008 | m38 | done | P-0064 | c4ae85e6 |
| tester | T-0009 | m39 | done | P-0069 | 1b04c2c2 |
| tester | T-0010 | m40 | done | P-0073 | dd176bb1 |
| tester | T-0011 | status | done | P-0074 | bb81c78d |
| tester | T-0012 | - | done | P-0098 | 10d7f514 |
| tester | T-0013 | records | done | P-0103 | f060c658 |
| tester | T-0014 | imports | done | P-0112 | da5cda38 |
| tester | T-0015 | p19 | done | P-0151 | de3b933f |
| tester | T-0016 | p20 | done | P-0156 | af1b1aa7 |
| tester | T-0017 | skill-contracts | done | P-0162 | a12bb725 |
| tester | T-0018 | skill-contracts | done | P-0164 | 3a4d0e2b |
| tester | T-0019 | ci | done | P-0166 | 846f790e |
| tester | T-0020 | memory | done | P-0169 | 8e9366c9 |
| tester | T-0021 | daemon | done | P-0171 | ca55bd9f |
| tester | T-0022 | clean-and-preflight-flow | done | P-0182 | 6332bb5e |
| tester | T-0023 | portability | done | P-0185 | 05eaf830 |
| tester | T-0024 | daemon | done | P-0187 | 7edc6390 |
| tester | T-0025 | - | done | P-0189 | 03242c46 |

Rows whose PR is not merged carry no merged revision; the revision is read from
the PR record, not from this table. A task with no PR is a task whose deliverable
landed by commit without a PR record.

## Feature teams (rendered)

Shared services serve every feature and are attached to none: Architect, CEO, CFO, COO, CTO, Project Manager, Release Engineer, Reviewer, Security Auditor.

| feature | state | owner | squad | paths |
|---|---|---|---|---|
| F-0001 | ready | TeamLeader | - | .github/workflows/, scripts/, tests/, docs/guide/ci.md, docs/Team/Evolution.md |

## In flight

| agent | task | prio | state | artifact |
|---|---|---|---|---|
| developer | T-0097 · Find what actually writes the CRLF pid file in windows-latest unit-d-f | P0 | doing | - |
| developer | T-0098 · area=tests slips past the layer guard and creates a phantom coverage area | P0 | doing | - |
| developer | T-0099 · test_image_contract_is_complete pins the unpinned apt spelling, so any hadolint fix breaks it | P0 | review | - |
| developer | T-0100 · SLO stall computation mixes timezone-aware now with naive ledger timestamps | P0 | review | - |
| release-engineer | T-0007 · Certify CI green on the pushed revision and route any remaining red run | P0 | todo | - |
| release-engineer | T-0008 · Commit the rendered Board.md for the in-flight CI-fix tasks | P0 | todo | - |

The task queue (`teamwork.py task list <role>`) is authoritative for a task's
exact state; this table only says which lanes are open.

## M9 - release truth (closed)

The milestone is described in [Plan](Plan.md) M9 (goal, non-goals, deliverables,
dependencies and the acceptance criteria). Its rows are the close record: the
worktree was re-initialised for M11, so the shared queues no longer carry these
ids and this table cannot be regenerated. Each merged revision is still read from
the PR record `teamwork.py pr list` holds for that branch.

| role | id | area | state at the M9 close | pr | merged revision |
|---|---|---|---|---|---|
| architect | M9 T-0002 | architecture | dropped | P-0068 | - |
| architect | M9 T-0003 | architecture | done | P-0075 | 6642817b550cfa857f203304ab89c2e56454e0f4 |
| architect | M9 T-0004 | architecture | done | P-0079 | 5016c9ba3112ef0e32fefc30b1d4ec9fd7cf67e1 |
| architect | M9 T-0005 | ci | dropped | P-0081 | - |
| ceo | M9 T-0059 | release | done | P-0069 | b6deb2ce2be538856625a650d04d13378d327c66 |
| ceo | M9 T-0060 | - | done | - | - |
| ceo | M9 T-0061 | release | done | P-0070 | b6deb2ce2be538856625a650d04d13378d327c66 |
| ceo | M9 T-0062 | release | done | P-0067 | 7637265aad2bfbc3ddd2eb57fe980b6b7bf407da |
| ceo | M9 T-0063 | - | done | - | - |
| ceo | M9 T-0064 | docs | done | P-0082 | a0abd27789fb811f200e50b0be23d0c42de58b3e |
| ceo | M9 T-0065 | - | done | P-0096 | 2d3cdad650acf0273181450adec944ed42a76088 |
| ceo | M9 T-0066 | links | done | P-0098 | 9e96904cf0f723f139e9d0faec6131edeff7d3c2 |
| ceo | M9 T-0067 | - | done | P-0097 | f62539d6e0dfb8467a3531798a9a97fb5e01ecc0 |
| ceo | M9 T-0068 | - | done | - | - |
| ceo | M9 T-0069 | - | done | - | - |
| ceo | M9 T-0070 | links | done | P-0100 | e462b6d2ab013f4fab97e3683b8db90c96c485e6 |
| ceo | M9 T-0071 | - | done | P-0108 | 185930a07bd8d5fa98fff3963bfdc67502dd9454 |
| ceo | M9 T-0072 | - | done | P-0110 | 73abae71e17397a2f5fe7e6af31bbdc0be8ef80e |
| ceo | M9 T-0073 | - | done | P-0111 | c284799cf141981e173af49e467835488916baaa |
| ceo | M9 T-0074 | - | review | P-0115 | - |
| developer | M9 T-0005 | release | done | P-0073 | a0abd27789fb811f200e50b0be23d0c42de58b3e |
| developer | M9 T-0006 | release | done | P-0074 | 2f2763474695f77488637df7d1f6475c26a237e6 |
| developer | M9 T-0007 | makefile | done | P-0071 | bdae827c06c32e2aa310028d918fd21aafbb6f48 |
| developer | M9 T-0009 | release-consistency | done | P-0085 | 5016c9ba3112ef0e32fefc30b1d4ec9fd7cf67e1 |
| developer | M9 T-0010 | release | done | - | - |
| developer | M9 T-0011 | ci-contracts | done | P-0083 | a0abd27789fb811f200e50b0be23d0c42de58b3e |
| developer | M9 T-0012 | release-consistency | done | P-0080 | a0abd27789fb811f200e50b0be23d0c42de58b3e |
| developer | M9 T-0013 | release-consistency | done | P-0084 | bdae827c06c32e2aa310028d918fd21aafbb6f48 |
| developer | M9 T-0014 | - | done | P-0089 | ba51bce7fd44926232d7b95f9029148f67b5a52b |
| developer | M9 T-0015 | - | done | P-0091 | f08d444f88e0089446712d5d66af0058f8761567 |
| developer | M9 T-0016 | - | done | P-0095 | e06be40403888416d3b10d66578b74c28ea9647a |
| developer | M9 T-0017 | - | done | P-0094 | e06be40403888416d3b10d66578b74c28ea9647a |
| developer | M9 T-0018 | - | done | P-0101 | 27117c002f1627c1b141e480a17bb7954b19267e |
| developer | M9 T-0019 | - | done | P-0107 | 6ddc837d6880e45989f26cc22ccffaca8fc9946c |
| developer | M9 T-0020 | - | done | P-0106 | 6ddc837d6880e45989f26cc22ccffaca8fc9946c |
| developer | M9 T-0021 | - | done | P-0109 | 73abae71e17397a2f5fe7e6af31bbdc0be8ef80e |
| developer | M9 T-0022 | ci | done | P-0112 | 1c8836d6ba109c0ab2f5b551e70736e0a74543aa |
| developer | M9 T-0023 | ci | done | P-0113 | 1c8836d6ba109c0ab2f5b551e70736e0a74543aa |
| developer | M9 T-0024 | - | done | P-0114 | aaa4457ff7590898f56804cf495e09ccd2687be9 |
| reviewer | M9 T-0002 | - | done | - | - |
| reviewer | M9 T-0003 | - | done | P-0093 | 674cd795d91af76bf1f483ed94481a8afbc5771a |
| reviewer | M9 T-0004 | - | done | P-0102 | e462b6d2ab013f4fab97e3683b8db90c96c485e6 |
| tester | M9 T-0003 | - | done | P-0087 | 7cc3c74d9b3f3497c90f4526c117b8d33c9755fe |
| tester | M9 T-0004 | - | done | P-0092 | f08d444f88e0089446712d5d66af0058f8761567 |
| tester | M9 T-0005 | - | done | P-0103 | 27117c002f1627c1b141e480a17bb7954b19267e |
| tester | M9 T-0006 | - | done | - | - |
| product-manager | M9 T-0001 | traceability | done | P-0037 | 0c3816e9779e565b9fb1d0d65ddfdf4842f0366f |
| project-manager | M9 T-0001 | - | done | P-0034 | 69116cc |
| project-manager | M9 T-0002 | plan | done | P-0086 | 0e60134e20d0e0df05d71350a39cda1d7f978682 |
| release-engineer | M9 T-0001 | - | done | - | - |
| release-engineer | M9 T-0002 | release | done | P-0062 | a8dc95c2657727879a251ea0a984c0935fdc6fe4 |
| release-engineer | M9 T-0003 | ci | done | P-0076 | bdae827c06c32e2aa310028d918fd21aafbb6f48 |
| release-engineer | M9 T-0004 | - | dropped | - | - |
| release-engineer | M9 T-0005 | release | done | P-0072 | 7637265aad2bfbc3ddd2eb57fe980b6b7bf407da |
| release-engineer | M9 T-0006 | - | done | - | - |
| release-engineer | M9 T-0007 | release | done | P-0078 | bdae827c06c32e2aa310028d918fd21aafbb6f48 |
| release-engineer | M9 T-0008 | ci | done | - | - |
| release-engineer | M9 T-0009 | - | done | P-0090 | b6deb2ce2be538856625a650d04d13378d327c66 |
| release-engineer | M9 T-0010 | - | done | P-0104 | 22c48c03e89e4ace4c9b3aaed14e8cf49292e2c6 |
| release-engineer | M9 T-0011 | - | dropped | - | - |
| release-engineer | M9 T-0012 | - | done | - | - |
| security-auditor | M9 T-0001 | core | dropped | P-0023 | - |
| security-auditor | M9 T-0002 | - | dropped | - | - |
| security-auditor | M9 T-0003 | security | done | P-0051 | 4e1e53f |
| security-auditor | M9 T-0004 | - | done | P-0058 | a55e33a1597db50ee9e52595ae158ec8c3d3c0d2 |
| security-auditor | M9 T-0005 | privacy | done | P-0088 | a2f587b520fe1f70827b1e0e0ea909eca37f3a88 |

In flight at the M9 close, kept with the record:

| agent | task | prio | state | artifact |
|---|---|---|---|---|
| ceo | M9 T-0074 · Docs and tree hygiene: update stale README/docs claims, delete dead symbols, remove redundant banners | P0 | review | - |
## Dependency PRs (landed)

| PR | bump | outcome |
|---|---|---|
| #11 | `anchore/sbom-action` 0.24.0 -> 0.24.3 | closed; landed in `42c930b7752dc43f0c1dbf2c520a4cef94730458` via #17 |
| #12 | `actions/attest-build-provenance` -> `4d101475` | closed; landed in `42c930b7752dc43f0c1dbf2c520a4cef94730458` via #17 |
| #13 | `softprops/action-gh-release` -> `efb35369` | closed; landed in `42c930b7752dc43f0c1dbf2c520a4cef94730458` via #17 |

The three branches were rebased onto `42c930b7752dc43f0c1dbf2c520a4cef94730458` (the earlier red Windows jobs came
from the retired umask assertion, fixed in `f60489efbb85d809baa9513c247ac69d5f983525`), each passed 17/17 checks,
and they were landed as one reviewed commit. All refs keep the SHA-pinned style
(`uses: owner/action@<sha> # vN`). Missing `ci` and `dependencies` labels were
created so Dependabot can label future PRs.

## Closed history

| milestone | result | evidence |
|---|---|---|
| M1 package the engine | done | `scripts/verify_release.py` -> `OK - release verified` |
| M2 attractive docs | done | `mkdocs build --strict` green; `links` -> 0 |
| M3 independent verification | done | `docs/Team/Archive.md` verdicts |
| M4 publish | done | releases `v1.0.0`, `v1.0.1`, `v1.0.2` with wheel, sdist, `SHA256SUMS`, SBOM |
| M5a engine split + Windows green | done | commits `73cb0429c043b827a1b5f8fd37b1e68bc88fef7f`, `f60489efbb85d809baa9513c247ac69d5f983525`, `6bf81d35702dfd61eedea6eab26c0fd0b4e14ffa`; CI `39173857076` |
| M5b dependency upkeep + governance refresh | done | `42c930b7752dc43f0c1dbf2c520a4cef94730458` (T-0014), `42c930b7752dc43f0c1dbf2c520a4cef94730458` (T-0015), `42c930b7752dc43f0c1dbf2c520a4cef94730458` (T-0016) |
| M8 records hygiene | done | ceo T-0028, merge fields repaired, Plan de-duplicated, manifest re-pinned |
| M7 review fan-out + claims | done | Developer T-0001, merge `2e9f01581886073701105266533a6f0ad1542f10`, 10 new unit tests |
| M6 evidence packets + repro gate | done | T-0020..T-0025, `docs/Team/Archive.md`, merge `4a98b7af321740217db459f5310d52ccf9b12f61` |

## Blocked

| task | waiting on | owner | unblock action |
|---|---|---|---|
| release-engineer T-0015 - backfill the already-tagged release to npm, the evidence AC-22 is waiting on | the operator's one-time npm trusted-publisher configuration for `.github/workflows/release.yml` (or an `NPM_TOKEN` repository secret) | release-engineer lane; the CEO runs the dispatch, the lane publishes nothing | once the credential exists, the CEO runs the release workflow's dispatch path for the existing tags in ascending version order; the close is `npm view @nidvue/teamwork dist-tags` and `scripts/check_release_consistency.py --online` (rule R3) on the merged revision |
| purge of the pre-rewrite commit object | GitHub garbage collection or Support | CEO | owner decision: leave it, recreate the repository, or file a Support purge request. It is unreachable from any branch and was already unreachable when the history was rewritten |

## Duplicate or conflicting work

| what | owners | resolution |
|---|---|---|
| none | - | the frozen ownership table in [Architecture](Architecture.md) assigns exactly one writer per file |
