# Audit report

- generated: 2026-11-30T14:51:38
- team: Teamwork
- ledger: 2860 records, chain verified: True
- checkpoint: record #2860 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `86d18e0742c0adf5ec38208a9de16e77`
- git: 621cb59cecf4 on main, dirty: False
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
| docs/Team/Architecture.md | 234551 | `c2671904ed00a96f…` |
| docs/Team/Decisions.md | 504491 | `dd67e0e067447943…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 101363 | `3b1103f8305b1839…` |
