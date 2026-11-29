# Audit report

- generated: 2026-11-29T17:15:43
- team: Teamwork
- ledger: 1312 records, chain verified: True
- checkpoint: record #1312 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `5dd622e175e9f97d3e5251b9e4d2e123`
- git: 4fa6bc2d5ea0 on main, dirty: False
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
| docs/Team/Architecture.md | 216408 | `c482cd42716c0ee9…` |
| docs/Team/Decisions.md | 496829 | `c6f1cc2336a667e8…` |
| docs/Team/Plan.md | 101984 | `d0a810d1ab23976d…` |
| docs/Team/Project.md | 86639 | `7b200498aea1d320…` |
