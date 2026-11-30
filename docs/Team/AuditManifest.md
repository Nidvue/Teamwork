# Audit report

- generated: 2026-11-30T23:18:51
- team: Teamwork
- ledger: 3364 records, chain verified: True
- checkpoint: record #3364 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `f77f4af4cd36f15e2d053d0b26e449c1`
- git: cd12694ecaf2 on main, dirty: False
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
| docs/Team/Decisions.md | 512329 | `a9d9c226e10ede4a…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 106540 | `652250eeee063a26…` |
