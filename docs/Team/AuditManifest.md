# Audit report

- generated: 2026-12-04T17:57:41
- team: Teamwork
- ledger: 2265 records, chain verified: True
- checkpoint: record #2265 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `bfe819427f2da96cfad0c2aed8fe3d3e`
- git: 8b18806e69e2 on main, dirty: True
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
| docs/Team/Architecture.md | 247636 | `3d22cf2c24bba38b…` |
| docs/Team/Decisions.md | 540921 | `32645b7bc3f1d2eb…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 107284 | `7c9691dcca227af0…` |
