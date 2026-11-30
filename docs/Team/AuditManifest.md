# Audit report

- generated: 2026-11-30T12:27:11
- team: Teamwork
- ledger: 2562 records, chain verified: True
- checkpoint: record #2562 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `01d46b15dfe922c3d2c5090d81a1bd9c`
- git: 35a7d79d05ee on main, dirty: False
- externally verifiable artifacts: 4
- local-only state files: 38

## Verification (external, no trust required)

```sh
teamwork.py ledger verify    # recompute sha256 chain over Ledger.jsonl
sha256sum -c <(jq -r '.artifacts[] | "\(.sha256)  \(.path)"' docs/Team/AuditManifest.json)
teamwork.py trace <T-id>     # follow any claim end to end
```

## Artifacts

| path | bytes | sha256 |
|---|---|---|
| docs/Team/Architecture.md | 223798 | `635731dd3bc1c468…` |
| docs/Team/Decisions.md | 502895 | `f6db45f6695917ff…` |
| docs/Team/Plan.md | 104083 | `7d9d4dd5127938f2…` |
| docs/Team/Project.md | 101363 | `3b1103f8305b1839…` |
