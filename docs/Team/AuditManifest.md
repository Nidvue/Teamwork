# Audit report

- generated: 2026-12-11T15:51:49
- team: Teamwork
- ledger: 849 records, chain verified: True
- checkpoint: record #849 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `cf35060c625af9b1f29ec352ec552005`
- git: 0a0eceb049c8 on main, dirty: False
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
| docs/Team/Architecture.md | 310578 | `270e8c1d78e5ee83…` |
| docs/Team/Decisions.md | 591333 | `3afdf6ab26f2c043…` |
| docs/Team/Plan.md | 108092 | `384e5e6567eaa395…` |
| docs/Team/Project.md | 112681 | `55b09939cc5cd261…` |
