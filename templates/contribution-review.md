# Contribution review checklist

Owner: Reviewer. Use this for every inbound mechanism bundle before it reaches
the registry. One unchecked row is a refusal, not a note.

Related: [Architecture](../docs/Team/Architecture.md) · [Decisions](../docs/Team/Decisions.md) · [Research](../docs/Team/Research.md)

## 1. Identity (E8)

- [ ] Every patch `From:` is `<Role> <role@agents.nidvue.com>`; no person, no operator account.
- [ ] `teamwork contribute intake <bundle>` passed E8; a re-authored patch needs a new bundle, not a waiver.
- [ ] The opener is the relay bot, never the deployment operator.

## 2. Reproduction

- [ ] The synthetic test fails on a planted defect and passes on the fixed tree, in the upstream repo.
- [ ] The failure names the same class the mechanism claims, not a neighbouring defect.

## 3. No gate weakening

- [ ] No deleted or skipped test; no deleted assertion without a replacement.
- [ ] `grades.undo_class` on the changed paths is `revert`, or an authorization is recorded with the intake row.
- [ ] No change to Makefile, pyproject.toml, `scripts/check_comments.py`, `grades.py`, `commands/review.py` or `.github/` without that authorization.

## 4. Network and dependencies

- [ ] No added `socket`, `urllib`, `requests` or `httpx` call in a test.
- [ ] Every added dependency carries a version bound; nothing unpinned lands in `dependencies`.
- [ ] The bundle's manifest hashes match every file it lists.

## 5. Consent and outcome

- [ ] `consent.json` names the deployment public key hash, not a person, path or host.
- [ ] The outcome row carries only `helped`, `hurt` or `none`, a deployment count and public-key hashes.
- [ ] `none` at K deployments retired the mechanism; a retired id cannot be taken again.

## 6. Refusal

- [ ] A failed row returns the bundle to its author naming the exact check and the missing evidence.
- [ ] A refusal never edits, redacts or weakens the patch; it rejects it.
