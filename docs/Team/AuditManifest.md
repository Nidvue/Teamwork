# Audit report

- generated: 2026-11-30T09:41:46
- team: Teamwork
- ledger: 2284 records, chain verified: True
- checkpoint: record #2284 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `e41d171b3144ed38666ac10a0314052e`
- git: 96031eda3afb on main, dirty: False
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
| docs/Team/Architecture.md | 219783 | `c5194745e9f249fe…` |
| docs/Team/Decisions.md | 497849 | `443650fb16748254…` |
| docs/Team/Plan.md | 101984 | `d0a810d1ab23976d…` |
| docs/Team/Project.md | 98468 | `3961b416b43475e3…` |
