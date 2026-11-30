# Audit report

- generated: 2026-11-30T02:08:43
- team: Teamwork
- ledger: 2070 records, chain verified: True
- checkpoint: record #2070 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `3f0f05a5096247f1e9731ec650e7e990`
- git: fd4d6c4e15e8 on main, dirty: False
- externally verifiable artifacts: 4
- local-only state files: 34

## Verification (external, no trust required)

```sh
teamwork.py ledger verify    # recompute sha256 chain over Ledger.jsonl
sha256sum -c <(jq -r '.artifacts[] | "\(.sha256)  \(.path)"' docs/Team/AuditManifest.json)
teamwork.py trace <T-id>     # follow any claim end to end
```

## Artifacts

| path | bytes | sha256 |
|---|---|---|
| docs/Team/Architecture.md | 218519 | `e8029d43438db2df…` |
| docs/Team/Decisions.md | 496829 | `c6f1cc2336a667e8…` |
| docs/Team/Plan.md | 101984 | `d0a810d1ab23976d…` |
| docs/Team/Project.md | 97155 | `f7907d4020ef8fa3…` |
