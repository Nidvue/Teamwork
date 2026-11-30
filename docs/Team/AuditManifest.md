# Audit report

- generated: 2026-11-30T01:19:48
- team: Teamwork
- ledger: 1839 records, chain verified: True
- checkpoint: record #1839 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `9e35b415a86e45091f31aba16c7a4ddf`
- git: b3d60e2998e1 on main, dirty: False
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
| docs/Team/Project.md | 95824 | `08b9f28f932ac305…` |
