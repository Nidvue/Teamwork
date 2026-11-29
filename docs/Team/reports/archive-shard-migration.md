# Archive shard migration - before/after proof

Owner: Architect.
Related: the Archive index (Archive.md) and the prior remap report (T-0084-archive-remap.md), named here rather than linked: neither carries an authored back-link to this record, and a one-way markdown edge fails `teamwork links` - the precedent is docs/Team/reports/M26-code-audit.md, which names its peers the same way.

- Source: `docs/Team/Archive.md` at `efe0c397` (sha256
  `87f51371dc16439f0defc7a4f31736dda28f3e44a4dfda67e870aedc213cc4e1`). The
  migration was regenerated after the M32 lanes merged, so the five archive
  entries added by those merges are included; the first pass at `9558d808` held
  727 entries and was superseded by this one.
- Entry count before: **731**; after: **731** (read back from the shards).
- Entry bytes joined in original order before: **4,840,108**; sha256
  `b3f673e2f5ff759831618d9b323dc9751c914030653777b1cc4cc3870151a5d5`.
- Entry bytes joined in original order after: **4,840,108**; sha256
  `b3f673e2f5ff759831618d9b323dc9751c914030653777b1cc4cc3870151a5d5` — identical.
- Shard files: **10**; largest: **524,003** bytes (limit 524,288); all under 512 KiB.
- `docs/Team/Archive.md` shrank from 4,831,734 to 233,454 bytes; its 1,362-byte
  header is byte-identical.
- Link check after the engine lane landed (this worktree rebased on `efe0c397`):
  `python3 scripts/teamwork.py links` -> `# issues: 0`.
- Privacy scan: `python3 scripts/privacy_scan.py --tree --allow
  .github/privacy-allow.txt` -> `PASS - 0 finding(s)`.
- No other documentation file was edited for the link check.

## Shard inventory

| Segment | Entries | Bytes |
|---|---:|---:|
| `2026-10-1.md` | 56 | 503,505 |
| `2026-10-2.md` | 61 | 511,883 |
| `2026-10-3.md` | 65 | 518,082 |
| `2026-10-4.md` | 61 | 519,318 |
| `2026-10-5.md` | 36 | 347,489 |
| `2026-11-1.md` | 84 | 524,003 |
| `2026-11-2.md` | 116 | 516,799 |
| `2026-11-3.md` | 63 | 519,417 |
| `2026-11-4.md` | 96 | 518,072 |
| `2026-11-5.md` | 93 | 362,172 |

Each shard carries a two-line header with a back-link to the index; every entry
below that header is copied verbatim: no deduplication and no rewriting of ids,
dates or evidence.
