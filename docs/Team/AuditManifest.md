# Audit report

- generated: 2026-12-01T21:01:52
- team: Teamwork
- ledger: 3756 records, chain verified: True
- checkpoint: record #3756 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `42802eb246097c606e76d5e4255deb81`
- git: 4ea9ef563ad5 on main, dirty: False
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
| docs/Team/Decisions.md | 523487 | `806d5a1334e5eb84…` |
| docs/Team/Plan.md | 105578 | `ae249b5384401177…` |
| docs/Team/Project.md | 106540 | `652250eeee063a26…` |
