# Audit report

- generated: 2026-12-09T23:10:08
- team: Teamwork
- ledger: 1809 records, chain verified: True
- checkpoint: record #1809 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `bf9984ec4303edaf1691049a94f7bf35`
- git: 7e5e6ef314d6 on main, dirty: True
- externally verifiable artifacts: 4
- local-only state files: 30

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
| docs/Team/Architecture.md | 310625 | `c11cd0a0182aafcf…` |
| docs/Team/Decisions.md | 583461 | `6cd3f29c21771264…` |
| docs/Team/Plan.md | 108092 | `384e5e6567eaa395…` |
| docs/Team/Project.md | 112681 | `55b09939cc5cd261…` |
