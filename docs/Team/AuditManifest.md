# Audit report

- generated: 2026-12-09T13:39:37
- team: Teamwork
- ledger: 583 records, chain verified: True
- checkpoint: record #583 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `875930a73b8831873a7d33f7dd0282c3`
- git: 422c09e48e46 on main, dirty: False
- externally verifiable artifacts: 4
- local-only state files: 26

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
| docs/Team/Decisions.md | 565696 | `ef2d30a884661e0a…` |
| docs/Team/Plan.md | 106611 | `9ba203953f246791…` |
| docs/Team/Project.md | 109873 | `c8e9ea97f57d43d8…` |
