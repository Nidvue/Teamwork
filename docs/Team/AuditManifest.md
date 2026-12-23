# Audit report

- generated: 2026-12-23T23:12:26
- team: Teamwork
- ledger: 911 records, chain verified: True
- checkpoint: record #911 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `3746a2a328fc65cb6661edc696b720a7`
- git: 63fa4e239ed2 on main, dirty: False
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
| docs/Team/Decisions.md | 644927 | `ed2b510554cb6bad…` |
| docs/Team/Plan.md | 110988 | `4c178a2d01a9c212…` |
| docs/Team/Project.md | 167532 | `330b11da15ab9475…` |
