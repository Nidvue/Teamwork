# Audit report

- generated: 2026-12-01T19:21:10
- team: Teamwork
- ledger: 3707 records, chain verified: True
- checkpoint: record #3707 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `a8021175b13b2d7479cdc2fe41fb88a1`
- git: aa2eca16bf2a on main, dirty: False
- externally verifiable artifacts: 4
- local-only state files: 46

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
| docs/Team/Decisions.md | 522400 | `049dc20eaff144dc…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 106540 | `652250eeee063a26…` |
