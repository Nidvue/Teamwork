# Documentation standard

Owner: CEO.

Reference for the /tw skill. Loaded on demand; `SKILL.md` keeps the
operating procedure.

Related: [Engineering](Engineering.md) | [Evidence](Evidence.md) | [Docs](Docs.md) | [State](State.md) | [Concurrency](Concurrency.md) | [Roles](Roles.md) | [Testing](Testing.md) | [Audit](Audit.md) | [Coordination](Coordination.md)

## Documentation standard (markdown, structured, linked)

Everything the team writes - memory, plans, designs, research, decisions, docs -
is **markdown**, structured for a human reader, and cross-linked both ways.
This is enforced: `teamwork.py links` fails on broken links, malformed URLs, bare
URLs and missing back-links, and `audit` includes link health.

### Structure

- One `# H1` per file; the title states what the document is.
- A one-line `Owner:` line naming the role that maintains it.
- A `Related:` line directly under the header with relative links to every
  document it interacts with (see the link graph below).
- Numbered `##` sections in reading order; `###` only when it earns its depth.
- Prefer tables and short bullets over paragraphs. One idea per bullet.
- Mark placeholders as `<like this>` so unfinished sections are obvious.

### Be concise (hard)

Saved content is read by humans under time pressure. Every file must be short
enough to scan.

- Lead with the conclusion; put the detail under it, never before it.
- One fact per line. Prefer a table row or a bullet over a paragraph.
- Write the smallest text that is still unambiguous. Delete anything the reader
  already knows, any restatement of the brief, and any sentence that only
  announces what the next sentence does.
- No filler: no "as mentioned above", "it is important to note", "in order to",
  "various", "several", "etc." Lists are exhaustive or they are not lists.
- Numbers over adjectives: "12ms p99", not "quite fast". `<command> -> <result>`,
  not "we verified it".
- A memory entry is **one line**: the fact, plus a key. If it needs three
  paragraphs, it belongs in a document, not in memory.
- Cap each section at roughly one screen. If it grows past that, split the
  document or move detail to a linked file.
- Rewrite, do not append. Documents and memory entries are kept current, not
  accumulated; stale text is deleted rather than left below new text.

### Prose pass (hard)

One style-only edit per page, after the facts are verified and before review.

- **Report, then edit.** `make prose` lists the hits; fix those, re-run, and record
  the pass in the self-check. Whole-page shape is reported, not rewritten.
- **Minimal edit.** Change only the hit. Every content word in the rewrite traces
  to the source; no invented detail.
- **No manufactured rhythm.** Do not split, merge or pad sentences to vary length.
  Sentence-length spread did not separate human from model text in the study below.
- **No forced bridges.** Not every paragraph needs to hook the previous one.
- **No conclusion colon.** State the fact instead of `the core is:`.
- **No word list as the mechanism.** A model can avoid every banned word and still
  read as a model.
- **Per-model fingerprints differ** (dashes, semicolons, quotes); identify the
  writer before applying a style rule.
- **Debunked as tells, never edit for them:** `first/second/in conclusion`
  connectors, precise numbers, `this means` restatements, summary-for-specifics.
- **Metaphor quality is a human judgement.** Leave it alone by default.

Source: [lieflat-less-ai-tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone)
(CC BY-NC 4.0) - accessed 2026-12-07. Findings cited, wording ours.

### Links

- **External references always carry a direct, working link plus an access date**:
  `- [title](https://full-url) - accessed YYYY-MM-DD`. Never cite a search page,
  a bare domain, or "the docs" without a URL. A claim without a link is
  `UNVERIFIED` and cannot justify a decision.
- **Internal references are relative markdown links** to the file
  (`[PLAN](Plan.md)`), never absolute paths and never bare file names in prose.
- **Bidirectional**: if A links to B, B links back to A. Put the back-link in the
  `Related:` line, which is why every shared document has one.
- Every decision cites the evidence and the documents it affects; every research
  claim cites its source; every task result cites the artifact and the command.

### Link graph (committed docs, every edge bidirectional)

```text
PROJECT ─ PLAN ─ BOARD ─ ARCHIVE
   │       │      │        │
   │       ├──────┴────────┴── RISKS ─ COSTS
   │       │                     │
   ├── ARCHITECTURE ─ DESIGN     │
   │        │                    │
   ├── RESEARCH ─────────────────┘
   └── DECISIONS  (links to ARCHITECTURE, RESEARCH, RISKS, COSTS, ARCHIVE, PLAN)
```

`teamwork.py links` verifies it. `.pi/` memory files link to `TaskQueue.md`,
`Role.md`, `ShortTermMemory.md`, `LongTermMemory.md`, global memory and the committed docs
they inform.
