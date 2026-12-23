# Audit report

- generated: 2026-12-24T00:58:32
- team: Teamwork
- ledger: 999 records, chain verified: True
- checkpoint: record #999 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `b3addfe51f525e7ace67c8b96fe6bdd7`
- git: 54d32702caba on main, dirty: False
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
| docs/Team/Architecture.md | 318115 | `50dd302a55579503…` |
| docs/Team/Decisions.md | 647947 | `a6fd533077ab3a6f…` |
| docs/Team/Plan.md | 110988 | `4c178a2d01a9c212…` |
| docs/Team/Project.md | 170641 | `0752c5898dbb07e2…` |
