# Audit report

- generated: 2026-12-05T19:22:14
- team: Teamwork
- ledger: 101 records, chain verified: True
- checkpoint: record #101 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `4cdd62f39d31eeb2d8a21b3e8ed0c6dd`
- git: 0d4083ac27b8 on main, dirty: True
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
| docs/Team/Architecture.md | 280595 | `09f163f17c41de10…` |
| docs/Team/Decisions.md | 547354 | `f4e1d06b79570a3d…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 107284 | `7c9691dcca227af0…` |
