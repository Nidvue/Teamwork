# Audit report

- generated: 2026-11-30T23:32:04
- team: Teamwork
- ledger: 3396 records, chain verified: True
- checkpoint: record #3396 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `b3f4eb1612b5517607951f05a6d08548`
- git: 3fb1327763a0 on main, dirty: False
- externally verifiable artifacts: 4
- local-only state files: 42

## Verification (external, no trust required)

```sh
teamwork.py ledger verify    # recompute sha256 chain over Ledger.jsonl
sha256sum -c <(jq -r '.artifacts[] | "\(.sha256)  \(.path)"' docs/Team/AuditManifest.json)
teamwork.py trace <T-id>     # follow any claim end to end
```

## Artifacts

| path | bytes | sha256 |
|---|---|---|
| docs/Team/Architecture.md | 246902 | `b2baa18d307d2188…` |
| docs/Team/Decisions.md | 514297 | `7b802003e5184ed0…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 106540 | `652250eeee063a26…` |
