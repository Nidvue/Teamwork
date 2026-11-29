# Audit report

- generated: 2026-11-29T15:55:05
- team: Teamwork
- ledger: 1182 records, chain verified: True
- checkpoint: record #1182 (the ledger.export event behind this manifest; later records are work that happened after it)
- head hash: `ccc2c1ac48a22791ceaaabd8757b3ce6`
- git: f3a43ecb0226 on main, dirty: False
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
| docs/Team/Architecture.md | 214883 | `cd64396e155bf1ec…` |
| docs/Team/Decisions.md | 495633 | `9535b1277419e515…` |
| docs/Team/Plan.md | 101984 | `d0a810d1ab23976d…` |
| docs/Team/Project.md | 83881 | `b32dfd56c9828d25…` |
