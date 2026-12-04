# Audit report

- generated: 2026-12-04T18:21:28
- team: Teamwork
- ledger: 2269 records, chain verified: True
- checkpoint: record #2269 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `e0fa233f962c8a14876412b7deefcf14`
- git: fcba99f33134 on main, dirty: False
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
| docs/Team/Architecture.md | 247696 | `b066734c6d822df7…` |
| docs/Team/Decisions.md | 543424 | `b5adce97744f9c5e…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 107284 | `7c9691dcca227af0…` |
