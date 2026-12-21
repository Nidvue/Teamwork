# Audit report

- generated: 2026-12-21T12:39:57
- team: Teamwork
- ledger: 144 records, chain verified: True
- checkpoint: record #144 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `cfa04f5fc5d31851e177c4af8d9e002f`
- git: 3aef4467651b on ceo/t-0002-export-m51-audit-manifest, dirty: False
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
| docs/Team/Architecture.md | 318115 | `50dd302a55579503…` |
| docs/Team/Decisions.md | 601243 | `426c241dae723418…` |
| docs/Team/Plan.md | 110086 | `fcf0c7961c004f16…` |
| docs/Team/Project.md | 116783 | `17e394a3ceed6ae1…` |
