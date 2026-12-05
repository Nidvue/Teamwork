# Audit report

- generated: 2026-12-06T00:05:17
- team: Teamwork
- ledger: 584 records, chain verified: True
- checkpoint: record #584 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `60b02014ceff23f741ee8f4fc03342e2`
- git: ba00707a3124 on ceo/t-0001-close-the-review-milestone-from-records, dirty: False
- externally verifiable artifacts: 4
- local-only state files: 34

## Verification (external, no trust required)

```sh
teamwork.py ledger verify    # recompute sha256 chain over Ledger.jsonl
head=$(jq -r '.git.head' docs/Team/AuditManifest.json)
jq -r '.artifacts[] | "\(.sha256)  \(.path)"' docs/Team/AuditManifest.json \
  | while read -r want path; do
      got=$(git show "$head:$path" | sha256sum | cut -d' ' -f1)
      test "$got" = "$want" || { echo "$path: $got != $want"; exit 1; }
    done
teamwork.py trace <T-id>     # follow any claim end to end
```

The hashes are a snapshot at `git.head`; a later edit to the working tree is
current output and does not change this snapshot.

## Artifacts

| path | bytes | sha256 |
|---|---|---|
| docs/Team/Architecture.md | 282562 | `138a2b08601c886a…` |
| docs/Team/Decisions.md | 556800 | `51673d76b9e2ed67…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 107284 | `7c9691dcca227af0…` |
