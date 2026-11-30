# Audit report

- generated: 2026-11-30T16:01:50
- team: Teamwork
- ledger: 3011 records, chain verified: True
- checkpoint: record #3011 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `dba4d661d4870a6a101561b465ca3a3d`
- git: 8bd510027cf3 on main, dirty: False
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
| docs/Team/Architecture.md | 240720 | `7cb40433cc01ee9a…` |
| docs/Team/Decisions.md | 504491 | `dd67e0e067447943…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 101363 | `3b1103f8305b1839…` |
