# Audit report

- generated: 2026-12-21T13:02:18
- team: Teamwork
- ledger: 197 records, chain verified: True
- checkpoint: record #197 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `26248fd0b6478b5297cff9df6aab2a12`
- git: ded5dcac7721 on ceo/t-0003-export-pre-pr-audit-manifest-for-1-9-0-r, dirty: False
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
| docs/Team/Decisions.md | 601243 | `426c241dae723418…` |
| docs/Team/Plan.md | 110988 | `4c178a2d01a9c212…` |
| docs/Team/Project.md | 118098 | `410b08ae83b008dc…` |
