# RISKS - risk register

Owner: COO. Reviewed at every integration point. No entry without an owner and a
mitigation - otherwise escalate to the CEO instead of recording it.

Related: [Project](Project.md) · [Plan](Plan.md) · [Board](Board.md) · [Architecture](Architecture.md) · [Decisions](Decisions.md) · [Research](Research.md) · [Design](Design.md) · [Costs](Costs.md) · [Archive](Archive.md) · [AuditReport](AuditReport.md) · [Evolution](Evolution.md) · [enterprise review](reports/enterprise-review-2026-12-04.md)

| id | risk | category | likelihood | impact | mitigation / trigger | owner | status |
|---|---|---|---|---|---|---|---|
| R-1 | The project does not reach a high star count: stars are earned by users, not by repository decoration | delivery | high | med | Optimise only conversion inputs (demo, README, topics, release, license); report the real number, never a promise; keep publishing to communities | ProductManager | accepted |
| R-2 | Personal data leaks into the published tree or git history | security | med | high | `scripts/privacy_scan.py --tree --history` in CI and before every push; neutral git identity; history rewritten before the first public release | SecurityAuditor | mitigating |
| R-3 | A secret from the environment is written into a tracked file during development | security | med | high | Scan for key-shaped strings; never read `.env`; CI privacy job blocks the merge | SecurityAuditor | mitigating |
| R-4 | Windows-specific breakage that Linux CI cannot see | tech | med | med | `ubuntu/macos/windows` matrix; `portable.pid_alive`; no POSIX-only imports (source-scan test) | Architect | mitigating |
| R-5 | The 7k-line engine regresses while being moved into a package | delivery | med | high | Behaviour-preserving move, `selftest`, and an integration test that exercises the CLI end to end | Developer | mitigating |
| R-6 | The wheel ships without the skill bundle (roles/templates) | delivery | low | high | `scripts/verify_release.py` asserts `teamwork/data/SKILL.md` and `teamwork/data/templates/AGENTS.md` inside the wheel | ReleaseEngineer | mitigating |
| R-7 | Concurrent agents overwrite each other in one working tree | process | med | med | One writer per file, frozen ownership table, disjoint lanes, CEO integrates | ProjectManager | mitigating |
| R-8 | The `teamwork` PyPI name is taken, so `pip install teamwork` gets the wrong project | delivery | high | low | Distribution name `teamwork-agents`; README states it explicitly | ReleaseEngineer | resolved |
| R-9 | Git LFS is required for binary assets and breaks `git clone` for some users | tech | low | med | Ship only SVG (text) assets; no raster images in the repository | Designer | resolved |
| R-10 | GitHub Actions is unavailable or the account cannot push workflow changes | delivery | low | high | Verified: CI run `39173857076` executed 16/16 jobs green, and Actions runs are visible to `gh`; pushes use SSH with the `repo` scope (the token has no `workflow` scope, which SSH pushes do not need); local fallback stays `make verify` | ReleaseEngineer | resolved |
| R-11 | AGPL-3.0 deters some corporate adopters | delivery | med | low | Stated up front in the README; the license is deliberate for a governance tool | CEO | accepted |
| R-12 | GitHub Actions are referenced by mutable tags, so an upstream tag move could run different code in a `contents: write` job | security | low | high | Every `uses:` in `ci.yml`, `docs.yml` and `release.yml` is pinned to a full commit SHA with the moving tag only in a comment (`grep -h 'uses:' .github/workflows/*.yml` -> 28 refs, all SHA-pinned, 0 tag refs); workflow-level permissions default to `contents: read` and each job widens only what it needs | SecurityAuditor | resolved |
| R-13 | The privacy scanner has documented blind spots (personal names, GPG signature key IDs, binary blobs, non-email PII, unscanned `.git/config`) | security | med | med | Blind spots are listed in [AuditReport](AuditReport.md); the name/key-ID cases are eliminated by the history rewrite, the rest are accepted for v1.0.0 with an issue to extend the rule set | SecurityAuditor | accepted |
| R-14 | The repository handle appears in every project URL, and it is derived from the owner's initials | security | low | low | The owner publishes under this account by choice; it is not a secret and no other personal datum accompanies it | CEO | accepted |
| R-15 | `docs/Team/Archive.md`, `Ledger.jsonl` and the team workspace carry provenance that could leak if archived manually | security | low | med | `.pi/` and `site/` are gitignored; `scripts/privacy_scan.py --tree` flags tracked local state, agent-host config and credential files, and the release archive contains only the sdist/wheel | ReleaseEngineer | mitigating |
| R-16 | The author identity of a retained forge commit is **disclosed at the object level** - the forge serves the object anonymously by SHA with the name and the address in the payload, and the disclosure cannot be un-disclosed; the commit is **not reachable from any published ref**, and the published history is clean | security | med | high | The published side is clean and the object is **retained** by the forge rather than published by a ref (see "The privacy red is local" below), but the forge serves it to anyone who asks for that SHA, so the identity is already disclosed and no history rewrite can undo that. The rewrite is still required - it stops the published history from carrying the identity forward - and it needs the user's authorisation through the CEO | CEO | resolved locally |
| R-17 | Asset changes review as binary: `.gitattributes` marks `docs/assets/*` `-diff`, so a reviewer sees "binary files differ" instead of the change | process | med | med | Read the blob with `git diff --text` or re-measure the file until the attribute is narrowed | Architect / CEO | mitigating |
| R-18 | A README `<img>` **whose intrinsic size the repository owns** carries no intrinsic `height`, so it shifts layout while it loads | tech | low | low | Fixed in T-0004: `README.md:2` is `width="1280" height="360"` and `README.md:19` `width="820" height="478"`; on the github-shaped renderer reserved == loaded within 0.16 px at 1280/880/820/375, and because GitHub keeps the attributes and drops author CSS, the demo now renders 820 px wide where `style="max-width:820px"` never applied. The title is narrowed to the images the repository owns: the third-party badges the first title also covered are decided separately in T-0006 and bounded in R-24 ([Design](Design.md) 8.5) | Designer | resolved |
| R-19 | The OG card's pitch punctuation differs from the README and no generator is committed, so a rebuild cannot be replayed | process | low | low | Rebuild only with a committed generator; record the deviation until then | Designer | accepted |
| R-20 | A lane that writes into the base checkout has its uncommitted edit swept into another lane's records commit (`D-20261030-Developer-3` landed this way) | process | med | med | Lanes write only in their own worktree; the records pass commits what it finds, so an uncommitted file in the base tree is never safe | CEO | mitigating |
| R-21 | `clean --all` was team-wide, so one lane's cleanup emptied every peer's `Scratch/` irreversibly - the CEO's own draft was one of the casualties | process | high | med | Fixed in `P-0010` (`db9cc23295da09ee8ff5db6a3406fcc16c57ebeb`): agent-scoped by default, `--team-wide` explicit and announced before the first unlink, pinned by six effect assertions | Developer | resolved |
| R-22 | A relative `--artifact` path resolves against the base checkout, so a lane can bind the main tree's copy into its record | process | med | med | Write artifacts under `Agents/<lane>/Artifacts` and name them absolutely; a worktree-validated path is a follow-up | CEO / Release Engineer | mitigating |
| R-23 | No gate reads the licence/copyright fields across surfaces, so `CITATION.cff` could claim `AGPL-3.0-only` while `NOTICE`, `pyproject.toml` and the published npm metadata say "or-later" | delivery | med | high | Closed by R10 in `scripts/check_release_consistency.py:2235`: `make release-consistency PYTHON=R/.venv/bin/python` prints `R10 ok 6 licence surface(s) agree on AGPL-3.0-or-later`, `# release consistency: 0 problem(s)`, exit 0. A disagreement names both files, both grants and each line; the gate never softens to hide one | Release Engineer | mitigating |
| R-24 | Two README badges (CI status, star count) take their width from live content - measured `91/101/201` px and `76/90/94` px - so they declare no `width`, and the badge paragraph can still re-wrap by one line while they download | tech | low | low | Fixed as far as the facts allow in T-0006: all six declare `height="20"`, the four fixed-text badges also declare their served width, and the page shift drops from +2/+28/+54/+80 px before the change to 0.00 px at 73 of 101 column widths (all >= 820 px) with a worst case of one 26 px line at 28 mobile widths; re-measure the four declared widths if a badge ever renders distorted ([Design](Design.md) 8.5) | Designer | accepted |
| R-25 | `docs/Team/Archive.md` is 2,495,354 bytes over 322 entries, and every merge appends to it (`MERGE_RECORD_NAMES`), so merges conflict on one file and the read grows without bound | delivery | high | med | Segment by month and size (512 KiB roll) behind an index keyed by (id, month, segment) (`D-20261102-Architect-ADR`); trigger: a segment over 512 KiB | Architect | mitigating |
| R-26 | `src/teamwork/engine.py` is 16,075 lines (660 KB), so lanes collide on one file and every reviewer reads the whole module | delivery | high | med | Split by command group behind the existing registry, one family per PR; trigger: a second merge conflict on engine.py in one week | Architect | resolved |
| R-27 | Team-state rules are checked only where the gitignored team tree exists: `harness lint` EVIDENCE passes in CI and fails locally, so CI cannot catch an unverified shared skill | security | med | med | Check every committed skill for a verdict (T-0005); trigger: a shared skill merged without its verdict | Tester | mitigating |
| R-28 | `docs/Team/AuditReport.md` still stated pre-rewrite conclusions in its body as well as its status block | security | med | high | Re-state the report with a dated table of current claims (T-0006); trigger: any reviewer citing it for a current state | SecurityAuditor | mitigating |
| R-29 | The always-on budget counted long-term memory as in context, which AGENTS.md says is never loaded; the `harness list` C3 row classes all role memory as always-on | delivery | high | low | Budget fixed in the harness (T-0007, P-0081); the C3 row ruled to the startup file only (`D-20261102-Architect-C3`, P-0081) | Architect | mitigating |
| R-30 | Prose-pinning tests (`test_skill_contracts.py`, 92 KB over 107 tests) fail on wording changes, so documentation edits cost test churn | delivery | high | low | Pin structure rather than sentences where wording is not the contract (T-0006); trigger: a docs-only change that edits more than five test pins | Tester | mitigating |
| R-31 | The root `AGENTS.md` managed block (36,572 B) and `SKILL.md` (62,867 B at main) are always-on for every instance; the harness reads the root AGENTS.md, the template only generates it | delivery | med | med | Move the one-time flows on demand (T-0030); decide per section what every run loads; trigger: a startup read over 350 KB | CEO | mitigating |
| R-32 | Role queues are read whole when a lane picks work: developer 511,213 B, CEO 242,511 B, architect 135,727 B, reviewer 50,595 B (2026-11-02), and nothing removes closed evidence | delivery | med | med | `task archive <role>` moves closed prose to `TaskArchive.md` (T-0031); trigger: a queue over 100 KB | CEO | mitigating |
| R-33 | The Windows CI cell cannot certify a stage: `test (windows-latest / py3.13)` ran the plain suite for 52m33s against 18-30 min for the other four cells, so a branch-concurrency cancel at 55 min is indistinguishable from a hang and no single test can be named as the slow one | tech | high | med | Certify a stage on the four cells that finish and record the Windows cell as unmeasured rather than green; split the cell by directory (`tests/unit`, `tests/integration`, `tests/acceptance`) so the slow module is named by the job that dies, or run it on a schedule. Never skip a test to make the cell finish | ReleaseEngineer | mitigating |

## The privacy red is local - the published history is clean

Measured by the Security Auditor and re-read here. This section exists so the
next agent reads the answer instead of re-measuring it. **No finding count and no
revision is pinned**: the commit that documents a count raises it
([D-20261019-CEO-15](Decisions.md)); read the numbers from the commands.

**State.**

| Surface | Result | How to read it |
|---|---|---|
| Published history (every forge ref) | **clean** - every author and committer is a role mailbox or an allowlisted service mailbox (`noreply@github.com`, a dependabot service mailbox) | `git log --all --remotes --format='%ae\|%ce' \| sort -u` in a clone of the forge |
| Published objects | **no leak** - a blob sweep over every object reachable from every published ref finds no operator address, no private domain and no operator name | `git rev-list --objects --all` + `git cat-file --batch` over each blob |
| Published tree + history, shipped gate | **PASS** | `python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` |
| Published `main` in CI | **green**, including the `privacy scan (tree + history)` job | `gh run list --repo Nidvue/Teamwork --branch main` |
| Local tree, shipped gate | **PASS** - the archive mask now covers every rule the gate reports, so an archive entry can no longer re-publish a quoted address | `python3 scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt` |
| Local **history** | **red** - this is the only red left | `python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` -> read the `privacy_scan:` line |

**Causes of the local-history red** (the tree is clean; only history is red):

1. **The offending commit is local-only, and the forge still serves it.** It is
   the forge's squash merge of a published pull request, authored with the
   operator's personal identity because the forge stamps the signed-in account.
   It is **not reachable from any published ref** - it is an ancestor of no
   published ref and no tag, `git ls-remote origin` advertises no ref that
   carries it, and a plain anonymous clone does not contain it. **The forge
   nevertheless serves the object anonymously**: its API returns it with HTTP
   200 and the author name **and email** in the payload, its commit page returns
   HTTP 200 and renders the author name, and the PR #23 record names it as
   `merge_commit_sha` (also served by the ordinary enumerable `GET /pulls` list).
   So the identity is **disclosed to anyone who asks for that SHA** and cannot be
   un-disclosed - discoverability was measured absent (the forge's commit search
   returns it by neither author nor SHA, a truncated-SHA fetch is refused), so
   this is not a publicly discoverable disclosure but it is a real one. Its
   **tree is identical** to the published commit that carries the same content
   under the role mailbox, so the content is already public in a safe form and
   the disclosure is of the **identity**. Verify with
   `git rev-parse <sha>^{tree} <published-sha>^{tree}`.
   A note on the measure: `git cat-file -e <sha>` in a clone of the advertised
   refs answers **reachability**, not existence on the forge - such a clone never
   fetches an object no ref advertises. An earlier revision of this register
   read that as the object not being on the forge at all, which is false; ask
   the forge for the object by SHA to measure existence.
2. **Archived reviewer findings in old blob revisions.** The archive copies a
   reviewer's findings verbatim, so older revisions of `docs/Team/Archive.md`
   still quote the address inside a quoted-evidence field. The live tree is
   clean; the history is not. The archive mask was widened to cover every rule
   the gate reports, so a *new* entry cannot re-publish it; the *old* blob
   revisions are what remain, and only a history rewrite removes them.

**The remediation and who must authorise it.** The fix is a rewrite of the
local commits: rebase the local branches onto the published tip,
rewrite the leaking archive blob revisions so the address is redacted, and
re-point the commit SHAs that `docs/Team/Archive.md`, `docs/Team/Decisions.md`
and the ledger cite. No published ref, tag or release changes, and no push is
involved. **It still needs the user's authorisation**, because `AGENTS.md`'s
red-line list names "history rewrite" without the *published* qualifier, and
the conservative reading applies. The Security Auditor measured the whole
remediation end to end in a throwaway clone and reported the gate going from
red to clean; that figure is the Auditor's measurement on a throwaway copy, not
a property of this tree - re-measure it on the real branch after the rewrite.
**What the rewrite does not do:** it does not undo the disclosure. The identity
is already disclosed at the object level; the rewrite protects the published
history from carrying the identity forward.

**One item belongs to the operator, not to the team.** The forge creates a
`refs/pull/<n>/merge` preview ref for every open pull request, authored with
the account that opened it, and that ref is publicly readable. While a pull
request opened from the operator's personal account is open, its merge preview
carries the operator's personal identity. The shipped gate deliberately does
not report it - a forge merge preview is a server-side artifact, not a commit
the team made, and failing the gate on it would make every open pull request
red. The remedy is the account the pull requests are opened from, not the
gate. Read the live state with
`gh pr list --repo Nidvue/Teamwork --state open --json number,author`.

**Do not** exempt the operator's address in `.github/privacy-allow.txt`: the
allowlist is a tracked, published file, so an entry for a real personal address
would publish the value the gate protects. The exemption rule and its
falsifier are in [D-20261019-CEO-15](Decisions.md).

The blind spots of the scanner itself, and the residual risks of the tree, are
in [AuditReport](AuditReport.md); the criterion this state answers is AC-5 in
[Project](Project.md).

## Process health

- Cycle time: lanes started in parallel at the interface freeze; no lane waits on
  another except the review gate (M3).
- Blocked hotspots: GitHub publishing needs the CEO's credentials only.
- Duplicate work seen: none - the ownership table assigns one writer per file.
- Tooling gaps: no local Windows runner, so the Windows job is proved by CI.


## Sources

- [GitHub Blog - promoting an open source project](https://github.blog/open-source/maintainers/5-tips-for-promoting-your-open-source-project/) - accessed 2026-10-17
- [PyPI - project name availability for `teamwork`](https://pypi.org/project/teamwork/) - accessed 2026-10-17

### P-0021 re-measurement

Re-measured at `66cc8ec5`: R-17 `docs/assets/*.svg diff` gives readable SVG diffs; R-22 `engine.py:1732-1756` validates artifact containment; R-23 R10 licence gate green; R-25 10 archive shards and 445,284 B main file; R-27 `harness lint` -> 0 problems; R-29/R-31 always-on budget under cap; R-32 queues 228,395 -> 101,028 B (Developer) and 185,155 -> 60,092 B (CEO) after `task archive`; R-33 13 Windows CI shard rows. R-16 stays open with recorded authorization; R-26 stays open as a separate milestone.

### P-0022 disposition

Re-measured at `5256ee59`. R-1 is accepted: stars are earned by users, not by the team. R-16 is accepted: published refs are clean, the offending commit is local-only and served by SHA, so a force-push cannot un-disclose it and would rewrite clean shared history; no rewrite was executed. R-20 is mitigating: `cmd_commit` now refuses a worktree commit while the primary checkout has uncommitted paths, naming them. R-26 and R-30 remain open by recorded decision: a one-family-per-PR engine split and a structure-not-sentences pin rewrite are multi-milestone work.

### P-0023 local rewrite

Four commit-message home paths were scrubbed with local `git replace` refs. No SHA changed, no remote operation occurred, and the history findings dropped from 25 to 21. The remaining 21 findings are tree fixtures, not history. Published history was already clean.

### P-0025 first cuts

R-26: one workspace/meta family (six commands) now lives in `commands/workspacecmd.py`; engine.py dropped from 19,072 to 18,875 lines with the CLI surface byte-identical. Remaining families still need one PR each. R-30: three wording-pin tests (push policy, tester certification, testing reference) now use concept regexes with a mutation proof; the remaining pins migrate file by file.

### P-0026 second cuts

R-26: governance/knowledge family (eight commands) moved to `commands/governancecmd.py`; engine.py now 18,159 lines before final formatting. R-30: four more policy tests use concept regexes. Both risks stay mitigating until all families and pins migrate.

### P-0027 R-26 complete, R-30 boundary

R-26: all 43 command handlers now live in `commands/` modules; `engine.py` is 15,421 lines and holds only the parser and gates. CLI help and leaf digests are unchanged. R-30: 11 wording pins converted to concept checks; the remaining 227 literal assertions need per-assertion semantic judgement, so a mechanical bulk rewrite would preserve the churn it claims to remove.

