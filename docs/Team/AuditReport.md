# AUDIT REPORT - privacy and personal data

Owner: Security Auditor.
Related: [Project](Project.md) · [Architecture](Architecture.md) · [Risks](Risks.md).

## Status

Dated facts, measured 2026-11-02 on `main` at `7f52e5a92b4a48a3a0c1b0f3a34dc96cba0e3f51`. A claim without a date is
not current; re-run the command before relying on it.

| Claim | State on 2026-11-02 | Measured by |
|---|---|---|
| Tree holds no personal data | PASS, 0 findings | `python3 scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt` |
| Tree and history hold no personal data (gate) | PASS, 0 findings, exit 0 | `python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` |
| R5, the local history rewrite | Closed, performed under the CEO's authorization | `docs/Team/Project.md` gap G-8 |
| F-P1, the red gate from the unpublished commit | Closed (2026-10-25) | section 0 |
| Author identity of that commit | Disclosed at the object level; not undone by the rewrite | section 0, 2026-10-25 |
| F-P2, privacy job skipped on a prose-only push | Closed at `66cc8ec5`: `ci.yml` privacy job runs when `code` or `prose` is true | section 0 |
| F-P3, wording asymmetries | Closed at `66cc8ec5`: current AGENTS.md and references/Evidence.md no longer carry the two asymmetries | section 0 |

M26 re-measured the two gate rows on 2026-11-16 at `d6ab6d23`: both PASS with the
repository allowlist, both FAIL without it. Section 9 is that measurement and the
nine findings it produced.

The last two rows were not re-measured on 2026-11-02; they stay open until a
dated re-measurement closes them.

Sections 0 to 8 are the dated record of the audit. Where a statement reads "is
red", "is open" or "remains to be done", it was true on the date of its own
measurement, not today. The record below is kept as measured.

## 9. M26 audit - the red privacy gate (2026-11-16, `d6ab6d23`)

Owner: Security Auditor. Scope: the shipped product (`src/teamwork`, `scripts/`,
`.github/workflows/`, `extensions/`) and the privacy gate itself. Audit only - no
code changed by this measurement.

### 9.1 The red gate, classified

| Measurement | Result | Command |
|---|---|---|
| Tree, no allowlist | FAIL, 31 findings, exit 1 | `python3 scripts/privacy_scan.py --tree` |
| Tree, allowlist | PASS, 0 findings, exit 0 | `python3 scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt` |
| History, no allowlist | FAIL, 3063 findings | `python3 scripts/privacy_scan.py --history` |
| Everything, no allowlist | FAIL, 3094 findings | `python3 scripts/privacy_scan.py --all` |
| History, allowlist | PASS, 0 findings, exit 0 | `python3 scripts/privacy_scan.py --history --allow .github/privacy-allow.txt` |
| The gate CI runs | PASS, exit 0 | `python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` |

The operator's two numbers are the same gate measured without its allowlist:
3094 is `--all` (31 tree + 3063 history), not `--history` alone. No finding is a
real leak: every one is a value the repository already decided to publish, and the
allowlist exempts all of them (0 remain).

Tree, 31 findings by location: `.github/privacy-allow.txt` 9, `docs/Team/Decisions.md`
12, `tests/unit/test_privacy_scan.py` 8, `SECURITY.md` 1, `docs/Team/M9Acceptance.md` 1.

History, 3063 findings: `personal-email` 2004 (1994 author, 2 committer, 8 blob),
`home-path` 993 (3 distinct values, the three exempted path families), `api-token`
36 (1 distinct value: the fabricated probe), `agent-config` 28 (1 value:
`.pi/agent/npm`), `env-secret` 2 (2 fabricated passphrases). Every distinct value is
one of the nine allowlist entries.

### 9.2 The three sub-questions

1. **`tests/unit/test_privacy_scan.py`, 8 findings: real literals, correctly
   reported.** They are the values the allowlist itself pins - lines 826, 868-874,
   1209-1211 hold the probe token, the operator home path, the Windows user name and
   the operator address, because `test_shipped_allowlist_entries_are_narrow_and_justified`
   asserts the shipped entries verbatim. Exempting the test file by path would blind
   the gate to a real secret pasted there. Keep as measured.
2. **`.github/privacy-allow.txt`, 9 findings: self-exempting by design, and that is
   the accepted weakness.** A finding is exempt when the matched text matches a
   pattern, so the file holding the patterns matches them; it is clean only when it
   is its own `--allow`. The control is the unit test above, which pins all nine
   entries as one anchored escaped literal each. The gate cannot audit the file that
   defines its own exemptions: that is finding S-4.
3. **History: no missing exemption class.** The dominant shape is one mailbox in the
   author field of the pre-rewrite history, plus three home-path families - all
   allowlisted with a CEO decision in the file's own comment
   (D-20261019-CEO-8/-15, D-20261020-CEO-4, D-20261031-CEO-2, D-20261101-CEO-3,
   D-20261110-CEO-8). Honouring the allowlist leaves 0 of 3063.

### 9.3 Is CI green because it is narrower, or is it missing the gate?

Neither. CI runs the identical command with the allowlist: `.github/workflows/ci.yml:474`,
`.github/workflows/release.yml:229`, `.github/workflows/docs.yml:83`, `Makefile:80`
(`--stores` there as well). CI is green for two reasons, and the second is the real
defect: it passes `--allow`, and a fresh clone has no local backup ref and no
reflog. The scanner's history scope is `_HISTORY_REVISIONS = ("--all", "--reflog")`
(`scripts/privacy_scan.py:122`), so the verdict on one revision depends on the refs
in that one checkout.

### 9.4 Findings, ranked

| # | Severity | Where | Threat | Proof | Fix (one line) |
|---|---|---|---|---|---|
| S-1 | high | `src/teamwork/engine.py:6303` + `:6159` | Path traversal into an arbitrary ancestor directory: `instance add --name '../../ceo'` passes the role check (`resolve_role` strips to `ceo`) and `pascal` keeps the `..`, so `agent_dir` escapes the team tree. Retire already uses `safe_component` (`:6409`); add does not. | `python3 -c 'import sys;sys.path.insert(0,"src");from teamwork import names;print(repr(names.pascal("../../ceo")),repr(names.resolve_role("../../ceo")),repr(names.safe_component("../../ceo")))'` -> `'../../ceo' 'ceo' 'ceo'` | name the directory with `safe_component(pascal(args.name))` in `_instance_add`, as retire does. |
| S-2 | high | `.github/privacy-allow.txt:25-31` + `scripts/privacy_scan.py:802-852` | The allowlist is keyed on the matched value, not on a path: one line added there exempts that literal in every future file and every commit, and the file cannot report itself. | 9 tree + 2004 history findings vanish with one flag; `_is_one_escaped_literal` is the only control | keep the pinned-entry unit test as the gate for any new line, and require the CEO decision id in the same comment (already the convention). |
| S-3 | high | `scripts/privacy_scan.py:122`, `:1220-1249` | The same revision gets a different history verdict per checkout: `--all --reflog` walks a local `backup/main-pre-msgrewrite` and the reflog that CI never has. 2007 of 2012 flagged commits are reachable only from that ref. | 2007/2012 not ancestors of HEAD; `git for-each-ref --contains` names `backup/main-pre-msgrewrite` | print the ref set and the allowlist path in the one-line summary, so a PASS states what it covered. |
| S-4 | medium | `scripts/privacy_scan.py:1395-1410` (summary) | A FAIL line does not say whether an allowlist was applied: `privacy_scan: FAIL - 31 finding(s) in tree` is the same text with or without `--allow`. The red gate was read as a leak for exactly this reason. | the two runs above differ by one flag and neither line names it | append `allow=<path|none>` to the summary line. |
| S-5 | medium | `backup/main-pre-msgrewrite` (local ref) | 1994 author-mailbox findings of the pre-rewrite history are still in the object database under a ref. R5 removed them from `main`; one `git push --mirror` or a push of that ref republishes them. | `python3 scripts/privacy_scan.py --history` -> 1994 `author email` findings, 2007/2012 commits not ancestors of HEAD | keep the ref offline and say so in `Release.md`; deleting it is the CEO's call, not this lane's. |
| S-6 | low | `src/teamwork/records.py:335-337`, `engine.py:14397` | The record mask covers credential shapes only. A planted `ghp_...` became `<redacted-api-token>`; a planted `/home/operator` stayed verbatim. Stores are local and covered by `--stores`. | planted-value probe: `records.write_record` -> token masked, home path unchanged; a write with no mask installed raises `RuntimeError` (fail-closed) | none required; the control for paths is `make privacy` (`--stores`). |
| S-7 | low | `scripts/privacy_scan.py:991`, `src/teamwork/engine.py` | No shell surface: 0 `shell=True`, 0 `os.system`, 0 `eval`/`exec` in shipped code (2 grep hits are prose), 38 subprocess calls, all argv lists. A task title, packet or ledger value cannot reach a shell. | `grep -rn 'shell=True\|os.system\|eval(\|exec(' src/ scripts/ extensions/` -> 2 hits, both docstrings | none. |
| S-8 | low | `src/teamwork/engine.py:5205` | Context URIs refuse `\`, a leading `/`, a `C:` prefix and any empty/`.`/`..` segment, so a `..` climb is unknown rather than resolved. Verified for that surface only; the instance-name surface is S-1. | `sed -n '5205,5222p' src/teamwork/engine.py` | none. |
| S-9 | low | `.github/workflows/*.yml` | CI least privilege holds: workflow-level `permissions: contents: read` (`ci.yml:88`, `release.yml:93`, `docs.yml:52`), write scopes only per job (`docs.yml:103` pages + id-token, `release.yml:519` id-token + attestations), every `uses:` pinned to a full SHA, no `pull_request_target`. Supply chain: `dependencies = []`, hatchling build only, `src/` imports the standard library only, dev deps bounded. | `grep -rn 'permissions:\|pull_request_target\|uses:' .github/workflows/*.yml`; `sed -n '1,60p' pyproject.toml` | none. |

### 9.5 What blocks the release

Nothing in the gate: the operator's release command is green, measured above. The one
defect that needs a fix before the next release train is S-1 (path traversal on
`instance add`), and S-3/S-4 make a red verdict unreadable. S-5 is a data-disposal
decision for the CEO; this audit did not touch the ref.

## Status record (2026-10-21 to 2026-10-25, kept as measured)
**Superseded in part by the table above.** This is a dated measurement, not a
live dashboard. It was written against the revision whose local history still
carried the disclosed commit, and its conclusions have since been closed:

- **R5 (the history rewrite) is DONE, not open.** The CEO performed the
authorized rewrite of the unpublished local history; `docs/Team/Project.md` gap
G-8 records it as **closed**. Section 5's R5 table, and the R5 paragraphs below,
are the pre-rewrite state kept as evidence of what was measured and why.
- **The recorded findings are closed too.** F-1 and F-2 (the disclosed commit)
  closed with R5; F-9 (the ruling's own evidence line) closed when the entry was
  rewritten to name the rule instead of the value.
- **The gate is green, measured.** `python3 scripts/privacy_scan.py --tree
  --history --allow .github/privacy-allow.txt` -> `PASS - 0 finding(s) in tree,
  history`, exit 0, at the head of `securityauditor/t-0001-security-and-privacy-posture-audit-tree` (2026-10-25). The red that section 0
  below was written against is history, kept as measured: the same command at
  `14fb51e5cf422f02e2e807da6902569b4f69f7e3` (main, 2026-10-25) -> `FAIL - 2 finding(s)`, a **commit message plus
  one code comment on an unmerged branch** (**F-P1**), and the commit named there
  (`a4c726f`) has since been dropped and its reflog expired under
  `D-20261025-CEO`, so the disclosure is gone from every ref rather than
  exempted. The live measurement, the per-entry ruling on the allowlist and the
  hook, CI and red-line findings are **section 0** below; where the two disagree,
  section 0 is the current state.

The findings, the method and the threat model stand as the record of the audit
that justified the rewrite. Where this file says "is red" or "is open" or
"remains to be done", read it as "was true at the audited revision" - every such
statement is a measurement of that revision, not a task still owed.

**Conclusion at the audited revision.** The **tree** was clean, the **published**
history was clean, and the **local** history was **red**. The red is caused by one commit, and that commit is
in the forge. Three facts, kept separate, because they have different answers
and different remediations:

1. **Reachability.** The commit is **not reachable from any published ref** and
   is **not in the published history**: `git ls-remote origin` -> 40 refs, none
   advertising it; it is not an ancestor of published `origin/main` nor of the
   published `refs/pull/23/head`; a plain anonymous clone does not contain it; a
   truncated-SHA fetch is refused. The published side is clean: a full clone with
   every `refs/pull/*/head` fetched, swept object by object, finds no address, no
   name and no private domain.
2. **Service.** The forge nevertheless **serves the object anonymously**, with no
   authentication, to anyone who asks for that SHA: its API returns it with HTTP
   200 and the **author name and email in the payload**, its commit page returns
   HTTP 200 and renders the author name, and its PR #23 record names it as
   `merge_commit_sha` - a field the ordinary enumerable `GET /pulls` list also
   serves. The object is **retained** by the forge and served by SHA.
3. **Disclosure.** The author identity is therefore **already disclosed to anyone
   who asks for that SHA, and it cannot be un-disclosed**. Discoverability was
   measured **absent** (the forge's commit search returns it by neither author
   nor SHA, a truncated-SHA fetch is refused, a plain clone does not contain it),
   so this report makes no claim of broadcast, of public discovery or of a leak:
   it says the identity is **disclosed to anyone who requests that
   SHA**. What is **not** disclosed, and never was, is the identity of the
   account that opened the pull request: that account's public profile carries the
   display name but a null email, and the commit page renders the name but not the
   address.

**R5 was open at the audited revision - it is now closed.** The local history
rewrite was required because it protects the published history from carrying the
identity forward. It does **not** undo the disclosure, and this report does not
claim it does. The rewrite is a red line that needed the **user's** authorization
through the CEO; it was carried by `ceo T-0003` and performed under that
authorization (`docs/Team/Project.md` gap G-8). The text that follows is the
request as it stood before the rewrite.

**Words.** "Published" is reserved for objects reachable from a published ref. The
word for the object here is **retained** (the forge retains it and serves it by
SHA); the word for the identity is **disclosed** (disclosed at the object level).
The ruling that fixes this wording is `D-20261021-Reviewer-1` (tribunal, dispute
D-0003 round 3/3). It is cited by id and not by link: the decision entry is
carried on the Reviewer's own PR and is not on `main` at the time of writing, so
linking to it here would be a broken link until it lands. The dispute record
itself is in the team's local, gitignored tree
(`.pi/Teamwork/Teams/Teamwork/Disputes.md`, dispute D-0003) and is not a
committed document.

Without the allowlist the scanner still reports findings, and the difference is
exactly the allowlist. Every exempted value is one of two kinds, both documented
by shape in `.github/privacy-allow.txt`: a **path** (the harness install tree, the
harness session directory, one operator user name) or a **fabricated probe value**
a reviewer invented in order to prove the gate catches credentials, then quoted
into the archive as evidence. The probe values are credential-shaped on purpose -
that is what made them a good test - so this report does not claim the raw scan is
credential-free; it claims that nothing the scanner reports is a **live** secret,
and that no allowlist entry can hide one: a real token, key or password on an
exempted line is still reported by its own rule. The count is read from the run
and never pinned here, because the commit that documents a count raises it
(D-20261019-CEO-15, in `docs/Team/Decisions.md`).

## 0. Posture re-audit - 2026-10-25 (T-0001)

Owner: Security Auditor.
Related: [Risks](Risks.md) · [Project](Project.md).

This is the **live** posture, measured on this host. Audited revision
`14fb51e5cf422f02e2e807da6902569b4f69f7e3` (main), all refs included because
`--history` sweeps every blob and every commit message reachable from every ref;
measured 2026-10-25T14:43Z. Where an older section of this file states a
different state, this section is the current one.

**Re-measured after F-P1 was repaired** at the head of `securityauditor/t-0001-security-and-privacy-posture-audit-tree` (2026-10-25):
`scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt` ->
`PASS - 0 finding(s) in tree, history`, exit 0. The one red row in 0.1 and the
one open high finding in 0.2 are therefore recorded at their audited revision and
marked closed; every other row was re-run unchanged and still holds.

### 0.1 The six checks

| # | Check | Command (at the audited revision) | Result |
|---|---|---|---|
| 1 | privacy gate, tree | `scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt` | **PASS** - 0 findings, exit 0 |
| 1 | privacy gate, tree + history | same + `--history` | **PASS** - 0 findings, exit 0 at the branch head; at the audited revision this row was **FAIL** - 2 findings, exit 1 (**F-P1**, closed) |
| 1 | what the allowlist hides | the same command twice: `--history` **without** `--allow`, then **with** it | **without** `--allow`: **FAIL** - findings reported; **with** `--allow`: **PASS** - 0 findings, exit 0. Both numbers are read from that run and never pinned here, because the commit that documents the raw count raises it (see above). The pair is the whole claim, and it demonstrates the rule rather than a fraction: an entry may suppress **only** the value it names, and a credential finding on an exempted line is still reported by its own rule (0.3) |
| 2 | action pinning | every `uses:` in `.github/workflows/*.yml` | 37/37 on a full 40-hex sha (ci 19, docs 5, release 13); 0 unpinned, 0 tag or branch ref |
| 2 | least privilege | `permissions:` per workflow and per job | 3/3 workflows declare top-level `contents: read`; 15 jobs: 11 inherit it, 4 widen it and only as far as they need (0.2) |
| 2 | triggers and secrets | grep over the three workflows | 0 `pull_request_target`, 0 `workflow_run`, 0 `secrets.*`; `github.token` appears twice, as a step env var only (release.yml:109,363), never echoed |
| 2 | no echo of a token | `grep -rn 'echo.*token\|echo.*secret\|set -x'` | empty; the gate script scrubs `Authorization` out of any message (`_redact()`, check_release_consistency.py:411) and sends the token only to `*.github.com` hosts (`_is_github_host`) |
| 3 | credentials in the tree | `git ls-files \| grep -iE '(\.env\|credential\|secret\|id_rsa\|\.pem\|\.key\|\.netrc\|\.npmrc)'` | empty; `.gitignore` covers `.env*`, `*.pem`, `*.key`, `*.p12`, `*.pfx` |
| 3 | credentials in history | full-blob and all-commit-message sweep (row 1) | not one `private-key`, `personal-email`, `json-secret` or `.env`-file hit among the findings reported there; every hit is a path or a fabricated probe value (0.3) |
| 4 | code scanning | `teamwork.py code-scanning`; `gh api repos/Nidvue/Teamwork/code-scanning/alerts?state=open` | **readable, not unreadable** - `[]`, 0 open |
| 4 | the zero is live, not stale | `gh api .../code-scanning/alerts?state=all`; `.../code-scanning/analyses?per_page=5` | 3 historical alerts, **all `state: fixed`, none dismissed** (`py/clear-text-logging-sensitive-data`, scripts/privacy_scan.py:1008,1150,1161); python and actions analyses at `14fb51e5cf422f02e2e807da6902569b4f69f7e3` with `results_count: 0`, 2026-10-24T11:44Z |
| 4 | adjacent scanners | `gh api .../dependabot/alerts?state=open`; `.../secret-scanning/alerts?state=open` | both `[]` |
| 5 | hooks, installed | `teamwork.py hooks install` in a throwaway clone, then a plain `git commit` on `main` | **refused**, exit 1: "refusing to commit on 'main'" (**A-1**) |
| 5 | hooks, bypass 1 | `git commit --no-verify` on `main` | **accepted**, exit 0 - git cannot be stopped by a hook (**A-1**) |
| 5 | hooks, bypass 2 | `TEAMWORK_SKIP_HOOKS=1 git commit` on `main` | **accepted**, exit 0 - documented escape hatch (hooks/pre-commit line 5) (**A-1**) |
| 6 | red lines | AGENTS.md vs `references/Evidence.md` vs `roles/*.md` | no contradiction: the four weakening lines are verbatim in both policy files and no role card grants a forbidden action; two one-way wording gaps (**F-P3**) |

### 0.2 Findings

| ID | Severity | What, with evidence | Owner | State |
|---|---|---|---|---|
| F-P1 | **high** - gate red | Commit `a4c726f4b2ca` carries an absolute build path under the operator home directory **twice**: in its `Why:` line and in the comment at `src/teamwork/resources.py:27` of its own tree (a new blob, not the shipped one). `--tree --history --allow` -> `commit:a4c726f4b2ca:8 [high/home-path] message` **and** `src/teamwork/resources.py:27 [high/home-path]`; `--tree` alone is still **PASS**, so the shipped source is clean and the leak is on that branch only (`git branch -a --contains a4c726f4b2ca` -> `developer-1/t-0001-...`; the Windows form is absent from `origin/main` -> 0 occurrences of that shape). Unpublished, so the fix is free now; after the merge it needs a history rewrite. | Developer (`developer:T-0005`, P0 filed) | **closed** - the commit was dropped and the reflog expired (`D-20261025-CEO`), the consumer-email illustration was removed from the docs, and `--tree --history --allow` re-measures **PASS 0** at that head; nothing was exempted to get there |
| F-P2 | closed | The `privacy` job is skipped on a prose-only push to main: `gh api .../commits/14fb51e5cf422f02e2e807da6902569b4f69f7e3/check-runs` -> 6 skipped, including `privacy scan (tree + history)`; the only run at that sha is docs.yml (`actions/runs/39712543491`). Cause: `ci.yml:359` `if: github.event_name != 'push' \|\| needs.scope.outputs.code == 'true'`. Mitigated at PR time (any non-push event forces `code=true`) and by branch protection, but a merge commit created at merge time is never scanned by the PR run. `committer-guard` is **not** gated and did run. | Release Engineer (`release-engineer:T-0003`, P2 filed) | open |
| F-P3 | closed | Two wording asymmetries, no live conflict: `scope violation` appears only in AGENTS.md, and AGENTS.md forbids **logging** secrets while `references/Evidence.md` says "reading, printing or storing". The allowlist header also states the wrong mechanism (0.3). | Release Engineer / Technical Writer (`release-engineer:T-0004`, P3 filed) | open |
| A-1 | accepted | Local hooks are client-side and cannot stop `--no-verify`; that is git's own flag, not a defect of the hook. The control that holds is on the forge, and the forge was hardened after the audited revision - re-measured 2026-10-25: `gh api repos/Nidvue/Teamwork/branches/main/protection` -> `strict: true`, 20 required contexts including `privacy scan (tree + history)`, `committer guard` and the two `Analyze` lanes, 1 approving review, `allow_force_pushes: false`, `allow_deletions: false`, `required_conversation_resolution: true`; `gh api repos/Nidvue/Teamwork/actions/permissions` -> `sha_pinning_required: true`, so an action reference without a full commit SHA cannot be merged (the tree's 37 `uses:` were all 40-hex at the same reading); `gh api repos/Nidvue/Teamwork/rulesets` -> one active tag ruleset, `protect v* release tags` (on `refs/tags/v*`: deletion, non-fast-forward and update blocked, `bypass_actors: []`). Residual: `enforce_admins: false` (an admin bypasses every check) and `required_signatures: false`. | CTO / Release Engineer | accepted policy |

**Least privilege, job by job, and why the four widenings are right.** docs
`deploy` takes `pages: write` + `id-token: write` (it publishes Pages and the
OIDC token is what authorises it); release `attest` takes `id-token: write` +
`attestations: write` (build provenance); release `release` takes `contents:
write` (it creates the Release); release `consistency` restates `contents: read`
because its forge read is authenticated. Nothing takes `actions: write`, nothing
takes `packages: write`, and the workflow default stays read-only.

### 0.3 Ruling on the allowlist, entry by entry

Method: a throwaway git repository under `Scratch/` (17 files, fabricated values
only, never in this repository) scanned with and without the allowlist. Without
it: **14 findings over 12 files**. With it: **6 findings** - the Windows home
path, a POSIX home path for a *different* user name, an AWS-shaped key, a
non-exempt `sk-live-` value, the harness auth file, and a line carrying an exempt
home path **plus** a non-exempt token (the token was still reported). The other
six files were exempt.

| Entry (file order) | What it exempts, measured | Still justified? | Over-broad? | Could it hide a real leak? |
|---|---|---|---|---|
| 1. the harness install tree path | every `agent-config` finding whose matched text is that tree **or a path under it** (`.../settings.json` was exempt too) | **Yes** - it is the scanner's own fixture, the pre-fix blob of `references/Adapters.md` and the audit quotations of it in history, so `--tree` alone would be red by design; rewriting that unpublished history would invalidate commit SHAs quoted as evidence in `Archive.md` and `Decisions.md` | No: the value is an install path, and a sibling path (the harness auth file) was still reported | No: the exemption is scoped to the `agent-config` rule for that one path. A token, key or password on the same line is still reported by its own rule (measured) |
| 2. the operator user name as a POSIX home path | every `home-path` finding for that path **or a path under it**; a sibling user name was still reported | **Yes** - one archived reviewer finding and this file's own justification text quote it; a user name is not a credential; the exemption is fixed by shape, never by count, so it does not grow with the number of commits that document it | No: anchored and fully escaped; another user name does not match (measured) | Only the identity of that one user name, which is the disclosure the entry exists for and which is already in published `origin/main` (1 message occurrence). **Amended 2026-11-01 by `D-20261101-CEO-3`**: the Windows form is now exempted as one anchored literal, because the source fix turned out to be a published-history rewrite over the commits that carry it, with every descendant SHA cited as evidence; the exemption is the same single user name in its Windows spelling, a sibling user name and every credential rule stay armed, and the control is committed. The original ruling stands for every other shape. |
| 3-5. the three fabricated probe values (token, passphrase, placeholder) | the exact literals a reviewer invented to prove the gate **catches** a credential, then quoted into `Archive.md`; without the allowlist, history reports `Archive.md:744` `api-token` and `Archive.md:745` `env-secret` twice, with it none | **Yes** - they are the review evidence, and rewriting the unpublished history to drop them would invalidate the SHAs the archive cites | No: exact literals, no class, no wildcard, no alternation | Only a credential whose value is *literally* one of three invented strings - i.e. none. In tree mode they now suppress nothing at all (the two prose values produce no finding on their own), so they are purely historical-evidence exemptions |

**Ruling.** Keep all five. The matching is `re.search(value)`
(`privacy_scan.py:784,812,832`), so an unanchored entry *would* be a wildcard;
all five are `^...$` around escaped literals, which is why the measured behaviour
is exact-shape. The one structural caveat: the file matches its own literals, so
the gate cannot scan the file that configures it - every change to it is a
security-relevant change with no second gate, and it must be reviewed as one
(F-P3).

### 0.4 What this audit could NOT verify

- **The pre-push hook against a real remote.** Only `pre-commit` was exercised; a
  push is the Release Engineer's step and an external action, so
  `check_push`/force-update refusal is `UNVERIFIED` here.
- **Hook behaviour on a POSIX runner.** Measured on this Windows host only (Git
  for Windows `sh`). The hook's own note that the mode bit is not tested (it uses
  `-f`, not `-x`) was read, not measured on Linux.
- **How the forge scores a skipped required check.** I observed the `skipped`
  conclusion (F-P2); I did not observe a merge being allowed or refused because
  of it.
- **Repository settings beyond branch protection, the actions permission, the
  ruleset list and the alert APIs.** Secret-scanning push protection and the
  CodeQL default-setup configuration were not read.
- **Live remote state.** `origin/main` here is the local tracking ref; no
  `ls-remote` sweep of the forge was performed in this re-audit.

## 1. Scope and revision

| In scope | Out of scope |
|---|---|
| Tracked tree, git index, every blob reachable from every ref, commit author/committer/message metadata | The operator's global git config and machine (read, never published) |
| Packaging metadata, CITATION, CI workflows, community files | External services and accounts |
| A read-only walk of the whole working tree (untracked files included) | Third-party content inside ignored build caches |

- **Two surfaces are measured separately**, because they have different answers
  and different remediations: the **local** repository (the branch that is about
  to be pushed) and the **published** repository (every ref the forge holds,
  measured in a clone of the forge). At the audited revision the published
  surface was clean and the local history was red; a single "the repository is
  clean" sentence cannot carry both, which is why this report states them in a
  table. Both are clean now (the local side since R5).
- Revision audited: `main` at the tip `git rev-parse main` reported when this
  report was refreshed; the counts below are re-read on every refresh rather than
  pinned, because the commit that documents a count raises it. The same applies
  to the commit ids named here: the state is stated, the id is given as the
  evidence for that state, and no id is pinned as a permanent fact.
- Scanned: every tracked file (`git ls-files | wc -l`), every blob reachable from
  every ref plus commit metadata, and a manual walk of the working tree excluding
  `.git`, `.pi`, `.venv` and caches.
- The repo path, home paths and mailbox domains are redacted here; the raw
  evidence is held in the gitignored team workspace (`.pi/…/Global/GlobalMemory.md`,
  `Ledger.jsonl`) and in the CI log of the failing `privacy` job.

## 2. Method and tool

- `scripts/privacy_scan.py` - stdlib only, three combining sources: `--tree`
  (`git ls-files`), `--staged` (`git ls-files -s` + `git cat-file`), `--history`
  (`git rev-list --objects --all` + `git cat-file --batch`, plus commit metadata).
  `--all` combines them; `--allow FILE` exempts documented patterns; `--json`
  emits machine-readable output.
- Nine rule families, plus one separate yield: personal email, retired private
  domain, absolute home path, agent-config paths, API token/known prefix,
  `.env`-style secret assignment, JSON/config secret value, standalone
  high-entropy secret, and a PEM private-key header (`TODO`/`FIXME` carrying a
  credential is yielded outside `RULES`).
- **The tool is itself published**, so it keeps the matched value **out of the
  report entirely**, redacts the absolute repo root, and keeps the private
  domains out of plain text (reconstructed at runtime; extend with
  `TEAMWORK_PRIVATE_DOMAINS`). A privacy scanner must not become the leak. It
  has **no flag that prints a secret**: the report row names the *rule*, the raw
  value lives in an attribute of the finding that no reporting sink can reach,
  `--reveal` adds a stable `sha256:<12 hex>` fingerprint per finding, and
  `--reveal-to PATH` exports the raw values to a `0600` file the operator names
  (created `O_EXCL`, never overwritten, warned about on stderr). See section 7.1.
- Independent pass: the same rules were run over the full working tree
  (excluding `.git`, `.pi`, `.venv`, caches); plus manual review of
  `pyproject.toml`, `CITATION.cff`, `mkdocs.yml`, `.github/**` and the community files.
- **The published surface is measured in a clone of the forge**, not from the
  local `origin/*` refs, which can be stale: a plain anonymous clone
  (`credential.helper=` empty, pristine `HOME`) with
  `+refs/pull/*/head:refs/remotes/origin/pull/*` fetched, which pulls in every
  `refs/pull/*/head` the forge holds. The shipped gate is run there over the
  whole fetched ref set, and the object store is swept blob by blob for the
  operator's address, name and private domain (the scanner has **no**
  personal-name rule, so a name-only leak would be invisible to it). The clone
  and its scratch are removed when the measurement is done; nothing outside this
  repository's own `.pi/` tree is used as a working directory.
- **The measure states the question it answers.** A clone of the advertised refs
  measures **reachability**: an object no ref advertises is not fetched, so
  `git cat-file -t <rev>` in such a clone answers "is this object reachable from
  a published ref", **not** "does this object exist on the forge". The forge's
  own service is measured separately, by asking it for the object by SHA. An
  earlier revision of this report used the reachability measure to make an
  existence claim, and that claim was false; see section 7.2.

## 3. Threat model

| Datum | What a leak exposes |
|---|---|
| Personal email + private domain | Real identity, cross-account correlation, spear-phishing and credential-stuffing targets, PII under GDPR-style regimes |
| Commit author metadata | Permanent record in every clone/fork/mirror; deleting the file does not remove it; often harvested by scrapers |
| Absolute home path | OS username and machine layout; enables targeted local attacks and confirms the author's environment |
| API key / token (`sk-`, `ghp_`, `AIza`, `wandb_`, Slack, JWT `Bearer`) | Immediate account compromise, billing abuse, repository write access (supply-chain injection), data exfiltration |
| PEM private key | Host/TLS impersonation and traffic decryption |
| `.env`-style secret | Credential reuse across services; the classic forgotten-secret path |
| Credential in a `TODO`/`FIXME` | Usually a live secret left in code review notes |

Severity scale: **critical** credential/key, **high** identity/PII, **medium**
latent hygiene, **low** hardening. A high finding blocks the public release until
dispositioned (Architecture §9, `privacy` CI job).

## 4. Findings

> Evidence is written out as a shape, not as a value (`pin******.no`), because
> this report ships publicly. The scanner itself does not mask-and-print: it
> keeps the matched value out of the report entirely (section 7.1). The unmasked
> values are in the gitignored team workspace only.

| id | severity | rule | source / location | masked evidence | status |
|---|---|---|---|---|---|
| F-1 | high | personal-email | author metadata of the forge squash merge of PR #23, on local `main` | `pin******.no` | **CLOSED by R5** (the authorized rewrite, `Project.md` G-8) - three facts, in this order. (1) The commit is **not reachable from any published ref and is not in the published history** (`git ls-remote origin` -> 40 refs, none advertising it; not an ancestor of published `origin/main` nor of the published `refs/pull/23/head`; a plain anonymous clone does not contain it; a truncated-SHA fetch is refused), and the published side is clean. (2) The forge nevertheless **serves it anonymously by SHA**, with no authentication: its API returns HTTP 200 with the **author name and email in the payload**, its commit page returns HTTP 200 and renders the author name, and the PR #23 record names it as `merge_commit_sha` (also served by the ordinary enumerable `GET /pulls` list). (3) The author identity is therefore **already disclosed to anyone who requests that SHA**, and it cannot be un-disclosed. Discoverability was measured absent, so this is not a claim of broadcast, of public discovery or of a leak. Remediation: R5 (below) - the local history rewrite, which protects the published history from carrying the identity forward but does not undo the disclosure; it needs the user's authorization (ceo T-0003) |
| F-2 | high | private-domain | same commit, same author field | `z*****o` | **CLOSED by R5** - same commit and same remediation as F-1 |
| F-3 | medium | hygiene | working tree `site/` | mkdocs build output | resolved - `site/` is ignored and untracked (`git check-ignore -v site/` -> `.gitignore`: `site/`; `git ls-files site` -> nothing) |
| F-4 | low | identity | `github.com` URLs in pyproject/mkdocs/README/workflows/CITATION | account handle `Nidvue` | resolved - repository moved to `Nidvue/Teamwork` (2026-10-18); no tracked file outside `docs/Team/Archive.md` and this report carries the handle |
| F-5 | low | identity | operator global git config (not in repo) | personal name + mailbox | mitigated in-repo |
| F-6 | low | supply-chain | `.github/workflows/*.yml` | actions pinned to mutable major tags (`@v4`, `@v5`, `@v0`, `@v2`) | resolved - every action is pinned to a full commit SHA (`grep -hoE 'uses: [^ ]+' .github/workflows/*.yml \| grep -vE '@[0-9a-f]{40}$'` -> nothing) |
| F-7 | info | hygiene | `.pi/` and `.venv/` (gitignored) | home paths, private domain, personal mailboxes | residual risk |
| F-8 | info | boundary | the published side of the same object | no address, no name, no private domain | **measured boundary, not a finding of a leak** - the published side is clean and the object is **not reachable from any published ref**, and the content of the offending commit is already published safely under the role mailbox (identical tree, and that role-mailbox commit **is** in `origin/main`). So the published history carries no personal identity, and the disclosure is of the **identity** of the retained object, not of its content. This row is what keeps the risk proportionate: it bounds F-1 and F-2, and it is the reason the report distinguishes *reachability*, *service* and *disclosure* instead of compressing them into one adjective |
| F-9 | high | personal-email + private-domain | the **decision record of the ruling that governs this report** (`D-20261021-Reviewer-1`), on the Reviewer's own unmerged branch | `pin******.no` | **CLOSED** - the decision entry names the rule, not the value. Verified: `grep -nE '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' docs/Team/Decisions.md | grep -v 'agents\.nidvue\.com'` prints nothing, while the same pattern over a control line carrying an address prints it (`grep -cE` -> 1). Note the earlier revision of this row cited an ERE with `\w`, which GNU grep does not expand, so that command matched nothing and proved nothing. **As measured at the audited revision this was a NEW occurrence, not the old one.** The decision entry quoted the operator's address **literally** in its `evidence:` line, and the commit that carried it quoted the same address in its **commit message**. On that branch's tree the shipped tree scan was `FAIL` (the address, the private domain and two high-entropy false positives on the same line) where `main` was `PASS`: the occurrence was in the record that documents this very disclosure, so it reproduced the exact failure the gate exists to catch. It was never on `main` or on any published ref, so it was not published; had the ruling been merged as it stood, the shipped `privacy` CI job would have refused the push. **Remediation, since performed:** the entry names the rule instead of the value - the same treatment the archive mask already gives the review records (`docs/Team/Archive.md` carries `[redacted-personal-email]` where it used to carry the value) - and the commit message does the same |

F-1/F-2 root cause: the author of the squash-merged commit is the **account that
was signed in to the forge** when the merge button was pressed, not the role
mailbox the team commits under. A previous revision of this report recorded
these rows as resolved on the measured ground that the commit was "not an object
in this repository", and a later revision recorded them as open on the ground that
the forge did not hold the object. **Both claims were wrong, and both were
reachability claims used as existence claims**: a clone of the advertised refs
does not fetch an object that no ref advertises, so `git cat-file -t <rev>` in
such a clone measures reachability, not existence on the forge. The object
exists on the forge and is served by it (F-1, fact 2). The re-measurement is in
section 7.2, and the request that was withdrawn on the old measurement is
re-opened as R5.

The mode-by-mode residue, re-measured **at the audited revision**: `--tree` and
`--staged` reported nothing at all once `--allow .github/privacy-allow.txt` was
passed. `--history` with the same flag was red then (it is green since R5), and
the residue was the two causes above - older blob revisions of
`docs/Team/Archive.md` that quote the address inside a quoted-evidence field, and
the author field of the squash-merge commit. Without the allowlist the tree is
also red, and its residue is the allowlist file's own text, the scanner's own
tests (which must contain a credential-shaped probe, or they could not prove the
scanner catches one) and two home paths quoted as evidence in
`docs/Team/Decisions.md`. Those blobs cannot be corrected without rewriting
history, which is why the allowlist exists; the tree is where a new occurrence is
fixed at source. The rule is that a finding is either fixed at source or exempted
in that file with a written reason - never ignored.

## 5. Remediation

### Applied

| # | Action | Evidence |
|---|---|---|
| R1 | Repository-local git identity set to a **role** mailbox (`ceo` on `agents.nidvue.com`) so an accidental plain `git commit` cannot inherit the operator identity; per-commit role identities (`git -c user.name=... -c user.email=...`) still override it | `git config --local user.email` -> role mailbox `ceo` on `agents.nidvue.com`; `git log --format='%ae' main \| sort -u` -> every address is a role mailbox on `@agents.nidvue.com`, **except** the one author of the squash-merged commit (F-1) |
| R2 | Engine default identity domain is the `agents.nidvue.com`, overridable with `TEAMWORK_IDENTITY_DOMAIN` | `src/teamwork/engine.py` `IDENTITY_DOMAIN`; `teamwork.py identity --role developer` -> role mailbox `developer` on `agents.nidvue.com` |
| R3 | The scanner keeps the matched value **out of the report entirely** (it lives in an attribute of the finding, never in a report item), has no flag that prints a secret (`--reveal` prints a `sha256:` fingerprint; `--reveal-to` exports to a `0600` file), redacts the absolute root, and keeps private domains out of plain text | `scripts/privacy_scan.py`; `tests/unit/test_privacy_scan.py::test_reveal_never_prints_the_unmasked_secret`; see sections 7 and 7.1 |
| R4 | This report redacts every personal value so it cannot re-leak what it documents | this file passes `scripts/privacy_scan.py --tree` |
| R8 | The audit-manifest anchor is scoped to the workspace `TeamId`; a legacy manifest without one is historical and cannot make a new workspace look truncated | `ledger_verify`/`_audit_audit_trail` compare `team_id`; `tests/unit/test_ledger.py` covers same/foreign ids |

### R5 - CLOSED (was: withdrawn, then re-opened, then performed)

R5 asked the CEO for a **rewrite of the local history** so that a personal author
mailbox stops being reachable from the branch that was about to be pushed. **It
was open at the audited revision and has since been performed** under the user's
authorization (`docs/Team/Project.md` gap G-8). The ruling
`D-20261021-Reviewer-1` changed what the report says about the object; it did not
change whether the rewrite was needed.

**The three facts, restated as the state of the request.** Each row is the
measure and what it answers.

| Measure | Result | What it answers |
|---|---|---|
| `git ls-remote origin` | 40 refs, none advertising the object | no published ref reaches it |
| `git merge-base --is-ancestor <rev> origin/main` | rc 1 | it is not in the published `main` history |
| `git merge-base --is-ancestor <rev> refs/pull/23/head` | rc 1 | it is not in the published pull-request head |
| plain anonymous clone, then `git cat-file -t <rev>` | rc 128 - the object is not in the clone | a clone of the advertised refs does not carry it (**reachability**, not existence) |
| same clone, `git fetch --no-tags origin <full-sha>` | rc 0, the object is present and carries the operator identity | the forge **will serve the object by SHA** |
| same clone, `git fetch origin <truncated-sha>` | refused - "couldn't find remote ref" | the forge will not serve it by a partial SHA |
| `GET /repos/<owner>/<repo>/commits/<full-sha>` | HTTP 200, **author name and email in the payload** | the forge serves the object anonymously, with the identity attached |
| `GET /repos/<owner>/<repo>/pulls/23` and `GET /pulls?state=all` | both carry it as `merge_commit_sha` | the SHA is served by an ordinary, enumerable API call, not only by a direct GET |
| `GET /search/commits` by author, by `sha:` and by bare sha | `total_count 0` each | the object is **not discoverable** by a reader who does not already have the SHA |
| `GET /users/<login>` | display name present, email **null** | the account that opened the pull request is not identified by an address |
| full clone + `+refs/pull/*/head`, object-by-object sweep | no address, no name, no private domain | the **published** side is clean |
| `git rev-parse <rev>^{tree} <role-mailbox-rev>^{tree}` | the same tree id | the **content** is already published under the role mailbox; the disclosure is of the **identity** |

**What the request was for.** Rewrite the local commits so that the personal
address was not reachable from the branch about to be pushed: rebase the
local branches onto the **published** tip, rewrite the archive blob revisions
that quote the address so the value is redacted, and re-point the commit ids
that `docs/Team/Archive.md`, `docs/Team/Decisions.md` and the ledger cite. No
published ref, tag or release changes, and nothing is force-pushed.

**What the request was not, and could not be.** The rewrite **does not undo the
disclosure**. The identity is already disclosed at the object level: the forge
serves the retained object with the name and the address attached, and that fact
cannot be un-disclosed by anything this team does to its own history. What the
rewrite buys is that the **published history does not carry the identity
forward** - it stops the next push from adding the address to the published
refs, and it removes the address from the local archive blob revisions. The
disclosure and the rewrite are two different problems, and only the second one is
in this team's hands.

**Authorization: the user's, through the CEO - and it was given.** `AGENTS.md`'s
red-line list names "history rewrite" without a *published* qualifier, and the
conservative reading applies; the PUSH POLICY names "force-push,
published-history rewrite and retagging" as needing the CEO's explicit
authorization. The request therefore needed the **user's** authorization, and it
was carried by `ceo T-0003` and recorded as gap G-8 of `docs/Team/Project.md`.
This report recorded the request and the evidence; it did not itself authorize or
perform the rewrite. The base of the rewrite was fixed by D-20261020-CEO-8 (in
`docs/Team/Decisions.md`): the **published** tip, not the local tip or the local
merge base.

**What holds regardless of the rewrite.** R1 sets the repository-local identity
to a role mailbox, so a plain `git commit` cannot inherit an operator identity;
the published side carries the **committer guard** (a CI job that fails when an
account is stamped into `main`), so a host merge button cannot recreate this
condition unnoticed; and the published history carries no personal identity
today. The `privacy` CI job refuses a push that introduces a personal identity.

### Recommended to the file owners

- **R6 (`.gitignore`, owner of repository hygiene): closed.** `site/` (mkdocs
  build output: third-party minified JS whose text carries other people's
  mailboxes) is ignored: `git check-ignore site` -> `site`, rc 0
  (`.gitignore` carries the rule). `dist/`, `.pytest_cache/`, `.mypy_cache/`,
  `.ruff_cache/`, `.venv/` and `.pi/` are ignored for the same reason. An earlier
  revision of this report said `site/` was *not* ignored; that was measured before
  the rule was added and is corrected here, matching F-3 in the findings table.
- **R7 (Release Engineer): done.** Every `uses:` in the three workflow files is
  pinned to a full 40-hex commit SHA with its `# vN` comment beside it, so a moved
  tag cannot inject code into the release job that holds `contents: write` and
  `id-token: write`; Dependabot's `github-actions` group keeps the pins current.
  This is the item F-6 records as resolved, and it is struck from the residual-risk
  table below so the report cannot say both.
- **R9 (CEO / operator): the forge's pull-request merge preview.** The forge
  creates a `refs/pull/<n>/merge` preview ref for every open pull request,
  authored with the account that opened it, and that ref is publicly readable -
  so while a pull request opened from the operator's personal account is open,
  its merge preview carries the operator's personal identity. The shipped gate
  deliberately does **not** report it: a forge merge preview is a server-side
  artifact, not a commit the team made, and failing the gate on it would make
  every open pull request red. The remedy is the account the pull requests are
  opened from, not the gate. Read the live state with
  `gh pr list --repo Nidvue/Teamwork --state open --json number,author`; at the
  time of this refresh no pull request is open, so no such ref is live.

## 6. Residual risk

| risk | owner | status |
|---|---|---|
| **The author identity of the retained commit is disclosed at the object level and cannot be un-disclosed.** (1) The commit is **not reachable from any published ref and is not in the published history** (`git ls-remote origin` -> 40 refs, none advertising it; not an ancestor of published `origin/main` nor of `refs/pull/23/head`; a plain anonymous clone does not contain it; a truncated-SHA fetch is refused) and the published side is clean (no address, no name, no private domain in the swept reachable objects). (2) The forge nevertheless **serves the object anonymously by SHA**, with no authentication: its API returns HTTP 200 with the **author name and email in the payload**, its commit page returns HTTP 200 and renders the author name, and the PR #23 record names it as `merge_commit_sha` (also served by the ordinary enumerable `GET /pulls` list). (3) The identity is therefore **already disclosed to anyone who asks for that SHA** and cannot be un-disclosed; discoverability was measured absent, so no claim of broadcast, of public discovery or of a leak is made here. The **local history rewrite (R5) was required** - it protects the published history from carrying the identity forward - **but it does not undo the disclosure**. What the operator decides about the identity itself is outside this team's hands | CEO | **residual** - R5 was performed under the user's authorization (`Project.md` G-8), so the published history will not carry the identity forward; the disclosure already made at the object level is not reversible by the team |
| `.venv/` and `.pi/` contain the operator's home path, private domain and mailboxes; they are gitignored but a `git add -f` or a `.gitignore` edit would expose them | COO / all agents | accepted, monitored by `--tree` |
| ~~CI actions on mutable tags~~ - every `uses:` is pinned to a full commit SHA (F-6, R7) | Release Engineer | **closed** |
| A future commit made outside `teamwork.py commit` could use the global personal identity | all agents | mitigated by R1; the `privacy` CI job and the published-side committer guard catch it on push |
| A genuine secret typed into a PR before CI runs is briefly public in the PR diff | all agents | use `--staged` before committing; GitHub push protection is external |
| The decision record of the ruling that governs this report quoted the operator's address literally (F-9), in the record's own `evidence:` line and in the commit message that carried it | Reviewer (author of the entry), routed by the CEO | **closed** - the entry now names the rule instead of the value, and the shipped `privacy` gate passes on the tree |

## 7. Verification

Exact commands and their real output at this revision (values masked by the
scanner by design; the count is never pinned because documenting it raises it).

### 7.0 The three surfaces, measured separately

**Local tree - clean.**

```
$ python3 scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt
privacy_scan: PASS - 0 finding(s) in tree
$ echo $?
0
```

**Local history - red.** The number is read from the run, never pinned.

```
$ python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt
privacy_scan: FAIL - <n> finding(s) in tree, history
$ echo $?
1
```

The residue is the two causes, and the scanner's own JSON names them:

```
$ python3 scripts/privacy_scan.py --history --allow .github/privacy-allow.txt --json
  history:blob   docs/Team/Archive.md:<line>  personal-email / private-domain
  history:blob   docs/Team/Archive.md:<line>  todo-credential
  history:commit commit:<rev>:1                personal-email / private-domain   <- the author field
```

**Published history - clean.** Measured in a clone of the forge (method in
section 2), over every ref the forge holds, including every `refs/pull/*/head`:

```
$ python3 scripts/privacy_scan.py --tree --history --allow .github/privacy-allow.txt
privacy_scan: PASS - 0 finding(s) in tree, history
$ echo $?
0

$ git log --all --remotes --format='%ae|%ce' | tr '|' '\n' | sort -u
<one role mailbox per role, every one @agents.nidvue.com, plus the allowlisted
 service mailboxes the forge and dependabot use>
```

A blob sweep of every object reachable from every published ref finds no
operator address, no operator name and no private domain.

**Published `main` in CI - green**, including the `privacy scan (tree + history)`
job: `gh run list --repo Nidvue/Teamwork --branch main`.

### 7.1 The retained object: reachability, service, disclosure

The three facts, each with the command that produces it. **Reachability** and
**service** answer different questions and are measured by different means; a
clone of the advertised refs answers only the first.

**Reachability - the ref fact.**

```
$ git ls-remote origin | wc -l
40
$ git ls-remote origin | grep -c 5a13ba45678944397e36ca041e8bce576cc73ee4
0

$ git merge-base --is-ancestor <rev> origin/main; echo $?
1
$ git merge-base --is-ancestor <rev> refs/pull/23/head; echo $?
1
```

**Service - the object fact.** Measured by asking the forge for the object, in a
clone with `credential.helper=` empty and a pristine `HOME`:

```
$ git cat-file -t <rev>                          # in a plain anonymous clone
fatal: git cat-file: could not get object info    # rc 128 - the clone does not carry it
$ git fetch --no-tags origin <truncated-sha>
fatal: couldn't find remote ref <truncated-sha>  # rc 128 - a partial SHA is refused
$ git fetch --no-tags origin <full-sha>
rc 0 - the object is now present
$ git log -1 --format='%an <%ae>' FETCH_HEAD
<the operator's name and address>
```

The forge's own endpoints, asked for that SHA without authentication:

```
$ curl -s -o /dev/null -w '%{http_code}' https://api.github.com/repos/<owner>/<repo>/commits/<full-sha>
200
$ curl -s -o /dev/null -w '%{http_code}' https://github.com/<owner>/<repo>/commit/<full-sha>
200
$ curl -s https://api.github.com/repos/<owner>/<repo>/pulls/23 | grep merge_commit_sha
"merge_commit_sha": "<full-sha>"
$ curl -s 'https://api.github.com/repos/<owner>/<repo>/pulls?state=all' | grep -c <full-sha>
1
```

**Disclosure - the consequence, and the limit of discoverability.**

```
$ curl -s https://api.github.com/search/commits?q=author:<name>+repo:<owner>/<repo>
"total_count": 0
$ curl -s https://api.github.com/search/commits?q=sha:<full-sha>+repo:<owner>/<repo>
"total_count": 0
$ curl -s https://api.github.com/search/commits?q=<full-sha>+repo:<owner>/<repo>
"total_count": 0
$ curl -s https://api.github.com/users/<login>
"name": "<display name>", "email": null
```

The commit search returns the object by neither author nor SHA, a truncated-SHA
fetch is refused and a plain clone does not contain it: the object is **not
discoverable** by a reader who does not already have the SHA. The SHA is not a
secret, though - it is a field of the ordinary PR #23 record - so "whoever asks"
is a larger set than "whoever was given the SHA by a third party"; the
qualification is that the reader must know to ask. The account that opened the
pull request is not identified by an address: its public profile carries the
display name and a null email, and the commit page renders the name but not the
address.

**The content, separately.** The content of the retained object is already
published safely:

```
$ git rev-parse <rev>^{tree} <role-mailbox-rev>^{tree}
<the same tree id, twice>
$ git merge-base --is-ancestor <role-mailbox-rev> origin/main; echo $?
0
```

So the published tree ships the same content under the role mailbox, and the
published history carries no personal identity. What is disclosed is the
**identity** of the retained object, not its content.

### 7.2 The measure and the question it answers

The false claim this report previously made - that the forge did not hold the
object at all - came from a measure that answers a different question. A clone of
the advertised refs **does not fetch an object no ref advertises**, so
`git cat-file -t <rev>` in that clone is rc 128 for a reason that says nothing
about the forge's own store. The correction is procedural and is now the method
in section 2: state the measure, state the question it answers, and measure
existence separately by asking the forge for the object.

The words follow the measurements. "Published" is reserved for objects reachable
from a published ref; the object here is **retained**; the identity is
**disclosed** to anyone who asks for that SHA. Three wordings are withdrawn in
this revision, and so are the two risk characterisations the previous revision
used. They are listed here by description, not by quotation, so that a reader
grepping this report for a withdrawn phrase does not find it:

| Withdrawn wording | Why it is withdrawn |
|---|---|
| a claim that the object was not on the forge at all | false - the forge serves it (section 7.1) |
| a claim that the object was never, or not yet, on the forge | a reachability claim used as an existence claim, and it collides with the role-mailbox commit that **is** in `origin/main` and carries the same content |
| wording that read as a broadcast, a public discovery or a leak of the identity | discoverability was measured absent (commit search 0, truncated-SHA fetch refused, plain clone lacks the object) - the identity is disclosed on request, not broadcast |
| a risk row that said the exposure lay ahead of us rather than behind us | the disclosure happened at the object level, when the forge served the object with the identity attached |
| a risk row that reduced this to a containment task rather than a disclosure | the same reason - the disclosure happened; the rewrite does not undo it |

The disclosure happened. The rewrite was then performed; it did not undo the
disclosure.

### 7.2.1 The ruling's own record (F-9)

The decision record of the ruling that governs this report was measured the same
way, and it is where the disclosure is **reproduced in the tree** - which is why
it is a finding of its own and not a footnote to F-1.

Measured on the branch that carries the ruling entry, in a scratch extraction
(`git archive <rev> | tar -x -C <scratch>`, re-initialised as a git repo so
`git ls-files` works), with the shipped scanner and the shipped allowlist:

```
$ python3 scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt
docs/Team/Decisions.md:<line>: [high/private-domain] <redacted-private-domain>
docs/Team/Decisions.md:<line>: [high/personal-email] <redacted-personal-email>
docs/Team/Decisions.md:<line>: [high/high-entropy-secret] <redacted-high-entropy-secret>
docs/Team/Decisions.md:<line>: [high/high-entropy-secret] <redacted-high-entropy-secret>
privacy_scan: FAIL - <n> finding(s) in tree
```

The same scan on `main` is `PASS - 0 finding(s) in tree`. The two
high-entropy hits are the commit SHAs the evidence line quotes - the shape that
rule over-fires on - and the two identity hits are the operator's address and
private domain, quoted literally in the `evidence:` line of the entry that
documents the disclosure. The commit message of the same commit quotes the
address as well.

The two facts that keep this proportionate: the occurrence was **never on `main`
and never on any published ref**, so it was not published and not disclosed to
anyone who did not already have that branch; and the fix is the one the team
already uses elsewhere - **name the rule, not the value**. The archive mask had
replaced the quoted address with `[redacted-personal-email]` in exactly this way
(`docs/Team/Archive.md`). The ruling entry received the same treatment in both
the record and the commit message, which is why the finding is closed.

### 7.3 Without the allowlist

```
$ python3 scripts/privacy_scan.py --tree --history
privacy_scan: FAIL - <n> finding(s) in tree, history
```

The residue is the allowlist file's own text, the scanner's own tests, two home
paths quoted as evidence in `docs/Team/Decisions.md`, and the two causes above.

The gap between the runs is the allowlist, and the allowlist is
readable: `.github/privacy-allow.txt` carries one anchored, fully escaped literal
per exempted value family, each with the reason it cannot be fixed at source. No
entry exempts a credential - a token, key or password on the same line is still
reported, and `tests/unit/test_privacy_scan.py` proves both the narrowness of each
entry and that a neighbouring value is still caught.

### 7.4 Code-scanning: `py/clear-text-logging-sensitive-data` (alerts #1, #2, #3)

**Current state, re-measured at this revision.** All three alerts of this rule
are closed on the forge and the closure is a **fix**, not a dismissal:

```
$ gh api "repos/<owner>/<repo>/code-scanning/alerts?state=closed"
  #1  py/clear-text-logging-sensitive-data  state=fixed  dismissed_reason=null
  #2  py/clear-text-logging-sensitive-data  state=fixed  dismissed_reason=null
  #3  py/clear-text-logging-sensitive-data  state=fixed  dismissed_reason=null
```

A previous revision of this section triaged alerts #2 and #3 as **false
positives** and recorded the reasoning in D-20261020-SEC-1 (in
`docs/Team/Decisions.md`). That record is kept as written - it is the decision as
it was taken - but the **mechanism it described no longer exists**, and the alert
was closed by changing the code rather than by dismissing it. The reason is the
same finding the decision reached, reached the other way round: a sink that cannot
reach the value is better than a sink that is defended by a comment.

**What the scanner does now.** The raw matched value is not in the report at
all - not masked, not popped, not held in a key:

```python
class Finding(dict):
    """One report row, with the raw matched value held outside the mapping.

    Every reporting sink serialises *items*: ``json.dumps(report)`` walks the
    dict, the text report reads ``evidence``, and both end up in a CI log. A
    value kept as an attribute therefore cannot be published by any of them, so
    "the log never carries a secret" is a property of the shape rather than a
    promise held by one ``pop`` before one ``print``.
    """

    __slots__ = ("raw",)
```

The report row carries `"evidence": f"<redacted-{rule_id}>"` - the **rule name**,
not a partly masked preview of the value - and the raw value lives in
`Finding.raw`, an attribute outside the mapping, which every reporting sink
cannot reach. The only code that reads `.raw` is `--reveal` (which adds
`_fingerprint`, an unsalted truncated SHA-256) and `--reveal-to PATH` (which
writes to a `0600` file the operator names). There is **no** flag that prints the
value.

**Measured proof, re-run at this revision.** In a scratch extraction of `HEAD`
(`git archive HEAD | tar -x -C <scratch>`, re-initialised as a git repo so
`git ls-files` works) a synthetic credential was planted at runtime from parts
and committed:

```
$ python scripts/privacy_scan.py 2>&1 | grep leak_probe
leak_probe.txt:1: [critical/api-token] <redacted-api-token>
leak_probe.txt:1: [critical/env-secret] <redacted-env-secret>

$ python scripts/privacy_scan.py --reveal 2>&1 | grep leak_probe
leak_probe.txt:1: [critical/api-token] <redacted-api-token> (sha256:7873664f1ddd)
leak_probe.txt:1: [critical/env-secret] <redacted-env-secret> (sha256:7873664f1ddd)

$ python scripts/privacy_scan.py 2>&1            | grep -c '<planted value>'   -> 0
$ python scripts/privacy_scan.py --reveal 2>&1   | grep -c '<planted value>'   -> 0
$ python scripts/privacy_scan.py --json --reveal | grep -c '<planted value>'   -> 0

$ python scripts/privacy_scan.py --reveal-to .pi_reveal.txt
  stdout raw hits -> 0, stderr raw hits -> 0, file mode -> 600, file raw hits -> 2
  stderr: privacy_scan: WARNING - <n> unmasked value(s) written to .pi_reveal.txt
          (mode 0600). Delete it after remediation; never commit, copy into a
          ticket, or paste it into a chat.
```

Not one character of the planted value reaches stdout, stderr or the `--json`
output in any of the three modes, including `--reveal`; the only place it lands
is the `0600` file the operator named, with a warning on stderr. The report
names the rule instead of previewing the value, so the log cannot hand over a
prefix and a suffix of a credential either.

**Why the code-scanning rule stays armed.** The alert is closed by the fix, not
by an exclusion, so a genuine re-inroduction on this path alerts again. The
sink is also pinned by the team's own test, independently of the scanner's
opinion: `tests/unit/test_privacy_scan.py::test_reveal_never_prints_the_unmasked_secret`.

## 8. Sources

- [git-filter-repo](https://github.com/newren/git-filter-repo) - accessed 2026-10-17
- [GitHub: removing sensitive data from a repository](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository) - accessed 2026-10-17
- [GitHub: security hardening for GitHub Actions](https://docs.github.com/en/actions/security-guides/security-hardening-for-github-actions) - accessed 2026-10-17
- [GitHub REST API - commits](https://docs.github.com/en/rest/commits/commits) - accessed 2026-10-21
- Teamwork risk register R-2/R-3 (internal, `docs/Team/Risks.md`) - accessed 2026-10-17

## M22 - memory stores and the injected pack (2026-11-09)

Owner: Security Auditor. Related: [Risks](Risks.md) · [Project](Project.md) · AC-M22-5.

Measured at 2a0deeea682e2a2f472c7867366e5b379ad0587e, team root `.pi/Teamwork/Teams/Teamwork`, stores = `Global/*.md` + `Roles/<Role>/*.md`; the counts below are that baseline - 8 store files were rewritten between 09:55 and 10:01 the same morning, which is why a re-run of the same commands sees 71 lines in 13 files instead of the 68 in 12 recorded here.

- `rg -n -i 'api[_-]?key|token|secret|password|passwd|bearer|BEGIN [A-Z ]*PRIVATE KEY|sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16}' $TEAMWORK_ROOT/Global $TEAMWORK_ROOT/Roles --glob '*.md'` -> 68 lines in 12 files, **0 live credentials**: every hit is the word in prose or a rule name. High-risk shapes alone (`BEGIN ... PRIVATE KEY`, `sk-`, `ghp_`, `AKIA`, JWT) -> **0 hits**.
- `rg -n '/home/[a-z]|/Users/[A-Za-z]|C:\\Users' ...` -> **136 lines**, 133 of them the `/home/<operator>` prefix, in 20 files under `Roles/`; `Global/GlobalMemory.md` -> **0**.
- `python3 scripts/privacy_scan.py --tree --allow .github/privacy-allow.txt` -> **PASS, 0 findings, rc 0** - `.pi` is a skipped local-state dir for this mode (`scripts/privacy_scan.py:449`), so the tree mode alone does not cover the stores; the store mode does (`--stores`, below).
- `teamwork.py memory pack --role ceo --task T-0021` -> 2 record lines + footer, 518 record bytes; `--budget 320` -> 1 record (M-0001 dropped, 259+45 = 304 <= 320); `--budget 4000` -> both. Record lines are `- [id] kind | statement clipped to 200 chars | pointer` (`memorypack.py:280-284`, `STATEMENT_CLIP = 200`): never a full body.
- Parked records: candidates are filtered to `INJECTABLE_STATUSES = ("active","open")` (`memorypack.py:315-317`) against `PARKED_STATUSES = ("superseded","archived")`. The stores hold 2 injectable records for `ceo` (M-0001, M-0002, both `active`) and 0 for `developer`, so no parked record exists to observe; the exclusion was therefore measured on the packer itself - `pack([superseded, archived, active, open])` -> renders only `L-3`, `L-4` (0 parked).
- The pack carries no `/home/`, no `token`/`secret`/`password`, and pointers are store-relative (`memorypack.py:152-158`).

| # | Finding | Scope | Sev | Status |
|---|---------|-------|-----|--------|
| F1 | 133 absolute `/home/<operator>/...` host paths in 20 `Roles/*.md` files (worktree/TaskQueue lines) | stores | low-med | open - route to CEO for a scrub rule |
| F2 | a personal mail address (pattern `<local>@<domain>.<tld>`), 7 lines, `Roles/CEO/TaskArchive.md:19,25,36,163` | stores | med | **closed 2026-11-09** - the value class (address, private domain, operator name, forge account handle) is scrubbed from every team-local store; it is named by class and location only, never quoted |
| F3 | `privacy_scan` skips `.pi`, so no gate covers the stores; only a hand-run rg does | gate | med | **closed 2026-11-09** - the store scan shipped as `privacy_scan.py --stores` (`scripts/privacy_scan.py:1089` `scan_stores`, the flag at `:1271`, developer-1 T-0059) and `make privacy` runs it (`Makefile:80`: `--tree --history --stores --allow .github/privacy-allow.txt`); measured on the live stores -> `privacy_scan: PASS - 0 finding(s) in stores`, exit 0 |
| F4 | `_pointer` falls back to `path.as_posix()` when a record lives outside the team root, which would render an absolute host path | pack | low | accepted - no such store today |
| F5 | no live secret, no private key, no token in any store or in any rendered pack line | stores+pack | - | **verified** |

Residual: the stores are gitignored team state, not published files, so F1/F2 are disclosure to every lane that reads memory, not to the public repository; the injected pack (the standing leak surface) is clean on all five checks.

## Redaction of the operator datum (T-0008)

Owner: Security Auditor. Related: [Risks](Risks.md) · F1, F2.

- 2026-11-09: every `/home/<operator>` occurrence in this report was replaced by
  the `<operator>` placeholder. The finding, its counts and its locations are
  unchanged; only the host account name is gone, because a report about personal
  data must not be the copy that discloses it.
- Store scrub, same pass: 674 `/home/<operator>` lines in 62 files under
  `Roles/` and `Agents/` rewritten to team-root-relative paths (`Role.md`,
  `TaskQueue.md`, `TaskArchive.md`, memory and lesson stores). Re-measured
  `rg -c '/home/[a-z]' -g '*.md'` over the team root excluding `Runtime/` -> 0.
- Second pass, re-measured: the host-path class REGENERATES from the lane
  launcher, and the count grows by one lane run at a time - measured
  `rg -c '/home/[a-z]' -g '*.md'` over the team root excluding `Runtime/`
  at 2026-11-09T16:35Z -> **24 lines in 6 files**, every one a lane run
  transcript of the wave launched after the second scrub
  (`Agents/*/Runs/L-0141..L-0146.md`, 4 lines each, this lane included). The
  window is "lanes launched after the last scrub", so the number is a function
  of how many lanes started, not of how well the scrub ran: the same command read
  12 lines in 3 files (`L-0141..L-0143`) at the previous review revision. The
  earlier figure of 250 lines in 50 files does not reproduce at this revision
  and is withdrawn in favour of this command, this count and the artifact
  `Agents/SecurityAuditor/Artifacts/T-0008-regeneration-measurement.txt`. A
  scrub is not the fix; the generator that writes the lane start line is (F1,
  open).
- Personal data, second pass (this finding): the address, its private domain,
  the operator name and the forge account handle are replaced by
  `<redacted-personal-address>`, `<redacted-private-domain>`,
  `<redacted-personal-name>` and `<redacted-account-handle>` in 11 stores
  (`Roles/*/TaskArchive.md`, `Roles/Reviewer/LongTermMemory.md`, `Reviews.md`,
  `Disputes.md`, `Agents/*/Inbox.md`,
  `Agents/SecurityAuditor/Reports/M8-privacy-audit.md`,
  `Agents/Reviewer-1/Reports/D-0003-ruling.md`,
  `Agents/Reviewer-6/Runs/L-0019.log`). The evidence rows keep their `file:line`,
  their commands and their findings: the VALUE is replaced by its class marker,
  never the line, and the report itself keeps naming the class, never the value.
- The rule the next audit runs (security layer record TS-0075), measured on this
  revision: the personal-data class - `[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+[.][A-Za-z]{2,}`
  plus the operator's name, private domain and account handle - -> **0 real
  lines in any store**. Every remaining hit of the mail pattern is a role
  mailbox (`*@agents.nidvue.com`), a host stamp (`noreply@github.com`,
  `noreply@gitlab.com`) or a fabricated `@example.com` fixture string quoted
  inside review evidence (4 lines), and one false positive on a git range
  (`t-0058-...@b370de4..main`). The host-path class
  `'/home/[a-z]'` -> **24 lines in 6 lane run transcripts**, all in the
  regeneration window above: that is F1, open, not a regression of this scrub.
  The gate that now covers the memory stores is
  `python3 scripts/privacy_scan.py --stores --allow .github/privacy-allow.txt`
  -> PASS, 0 findings, exit 0. What it covers is exact, not "both classes
  everywhere": `store_paths()` (`scripts/privacy_scan.py:1067-1086`) returns the
  role and team stores - 30 files - and **no** file under `Agents/`, so a host
  path in a lane transcript (`Agents/<Instance>/Runs/*.md`) is still covered by
  no gate. That gap is F1 above and it is why the 24 transcript lines remain
  open. A non-zero line in `Ledger.jsonl` or `Settings.json` is the residual
  below.
- Residual, not scrubbed by design: 111 `/home/<operator>` lines in
  `Ledger.jsonl` and 1 in `Settings.json`, which are hash-chained or
  machine-read; rewriting them breaks `teamwork.py ledger verify`. The earlier
  figure of 197 was not reproducible at the rework revision and is withdrawn in
  favour of this measurement.
- F1 stays open: the scrub rule belongs in the generator that writes the lane
  start line and the `worktree:` record, so a fresh lane cannot reintroduce an
  absolute host path. Until it lands, every lane launch adds 4 such lines and
  the count above is stale the moment the next lane starts.

## 10. M26 S-1..S-4 closure - the security layer (2026-11-17, `a978c6b2`)

The verdict on the fixes, not the fixes: each row is the Security Auditor's run
of the command that already covers the case, so no layer is duplicated.

| Record | Layer | Command | Result at `a978c6b2` |
|---|---|---|---|
| TS-0134 | unit | `pytest -q tests/unit/test_instance_add_name.py tests/unit/test_privacy_scan.py` | 191 passed in 1.24s |
| TS-0135 | integration | `pytest -q tests/integration/test_docs_pipeline_flow.py tests/integration/test_release_workflow_flow.py -k 'privacy or gate'` | 16 passed, 30 deselected in 6.53s |
| TS-0136 | acceptance | `pytest -q tests/acceptance/test_operator_contracts.py -k privacy`; `privacy_scan.py --tree --allow .github/privacy-allow.txt` | 1 passed; PASS - 0 finding(s) in tree, exit 0 |

- S-1 (path traversal on `instance add --name`) stays closed: a traversing name
  is refused bare and inside its own role, and a legal name still creates the seat.
- S-2 (the allowlist is keyed on the matched value, not on a path, so one line
  exempts that literal everywhere and the file cannot report itself) stays
  covered by the control TS-0134 already runs:
  `tests/unit/test_privacy_scan.py::test_shipped_allowlist_entries_are_narrow_and_justified`
  at line 861 pins the nine shipped entries by exact value, asserts each is one
  anchored, fully escaped literal through `_is_one_escaped_literal`, and requires
  the justifying comment to carry its CEO decision id (`T-0001`, `T-0034`/
  `archived`, `D-20261110-CEO-8`) - so a new line cannot land without its
  decision id in the same comment. `test_the_narrowness_check_rejects_loose_entries`
  probes the predicate itself, so the guard cannot pass by accident. The
  disposition is the finding's own: keep that test as the gate for any new line
  and require the CEO decision id in the same comment.
- S-3/S-4 (`refs=`, `allow=`) stay closed: the parsers are exercised with
  `allow=[]` and crafted entries, and a FAIL without an allowlist says `allow=none`.
- The planted-credential control bites: a `ghp_` token in a scratch tree makes the
  real scanner subprocess FAIL and the matched value is never printed.
- **Not green in history scope, and the gate is not green as the release runs it:**
  `privacy_scan.py --tree --history --allow .github/privacy-allow.txt` at
  `a978c6b2` -> FAIL - 4 finding(s), exit 1. The findings are
  `[high/personal-email]` and `[high/private-domain]` on the **committer** email
  of `c6506157` and `eebcb3df`: authored as the role mailbox, committed by the
  host account. TS-0115 recorded the same command PASS at `b62ca71c`.
  Disposition is the CEO's and CTO's, tracked as A-0041: grant the history rule
  the host-committer exemption `teamwork.py identity --audit` already applies
  (`34a365d8`), or rewrite the history (a red line). Until then every release
  gate run exits 1 on two commits, and `--tree` alone stays green.
