# Audit report

- generated: 2026-11-30T22:01:13
- team: Teamwork
- ledger: 3191 records, chain verified: True
- checkpoint: record #3191 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `5cc31a0444df853430b08de619b55691`
- git: 9ad762314183 on main, dirty: False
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
| docs/Team/Architecture.md | 245102 | `a2a51e624d72c49f…` |
| docs/Team/Decisions.md | 507317 | `89756a5b9d5b767a…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 104231 | `79953cf2e8bab682…` |
