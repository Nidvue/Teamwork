# Audit report

- generated: 2026-12-04T19:52:11
- team: Teamwork
- ledger: 2402 records, chain verified: True
- checkpoint: record #2402 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `4d4f18af341fd5e72ca4cf7a7022f8b8`
- git: 581afab0660a on main, dirty: False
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
| docs/Team/Decisions.md | 543513 | `0b92c0b62e827a8a…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 107284 | `7c9691dcca227af0…` |
