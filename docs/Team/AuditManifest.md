# Audit report

- generated: 2026-11-29T22:06:33
- team: Teamwork
- ledger: 1588 records, chain verified: True
- checkpoint: record #1588 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `aa4f3f6a73e7d95207eccaa5da777da1`
- git: a0ec9d7e9b5d on main, dirty: False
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
| docs/Team/Project.md | 91900 | `e57bafe8d256b457…` |
