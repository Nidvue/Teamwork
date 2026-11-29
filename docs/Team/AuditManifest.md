# Audit report

- generated: 2026-11-29T20:02:29
- team: Teamwork
- ledger: 1443 records, chain verified: True
- checkpoint: record #1443 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `1e3384fae16f769db468f400ab68946d`
- git: 115f444d8d7d on main, dirty: False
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
| docs/Team/Architecture.md | 217836 | `0bcf07462f0d9ee2…` |
| docs/Team/Decisions.md | 496829 | `c6f1cc2336a667e8…` |
| docs/Team/Plan.md | 101984 | `d0a810d1ab23976d…` |
| docs/Team/Project.md | 88757 | `9c7c5abf92aed18c…` |
