---
name: tw-writing
description: "Use when writing any prose deliverable - articles, papers, essays, READMEs, guides, docs, reports, release notes, PR bodies, or long answers: pick one reader, build accessible yet scientifically rigorous explainers with failure-driven shallow-to-deep progression (general baselines to specialized solutions), state one claim, cut fluff, and revise by reorganising. Pairs with the prose gate, never replaces it."
kind: workflow
---

# tw-writing - one reader, one claim, revise by reorganising

Owner: CEO. Related: [AGENTS.md](../../../AGENTS.md), [prose gate](../../../scripts/check_prose.py), [scientific manuscripts](references/scientific-manuscripts.md), [detectors and evidence](references/detectors-and-evidence.md)

## 1. What it is

Five passes over one reader and centre; the gate catches surface tells, this skill governs judgement.

| Pass | Question | Done when |
|---|---|---|
| Reader | Who is this for? | one reader; scope, exclusions, exemptions, missing context pinned |
| Claim | What centre fits this genre? | explainers/articles: plain-language rigorous thesis; formal papers: scientific thesis; essays: arguable claim; specs/runbooks: caller contract |
| Draft | Does each paragraph move the last? | opening stands alone; local rules kept, rationale linked; syntax fits load |
| Revise | Keep, add, trim, restore, restructure, defer? | structure fixed; six verdicts (`add`, `restore`, `keep`, `trim`, `restructure`, `defer`) weighed; `HEAD` clean |
| Read | Where does attention drop? | drops fixed; concrete nouns checked; non-specialist retell clean; domain-skeptic rigor clean; read-aloud clean |

## 2. Scope, exclusions and Reader

State an explicit scope before editing prose; report missing input instead of scanning a repo unasked. Keep intact:

- Append-only ledgers (unless fixing an explicit defect): `docs/Team/Archive.md` entries and accepted `docs/Team/Decisions.md` history.
- Generated deliverables (edit at source and re-render): `docs/Team/Board.md`, `docs/Team/AuditManifest.json`, and `AGENTS.md` blocks from `templates/AGENTS.md`.
- Vendored copies and snapshots.
- Python docs: docstrings and Markdown, never `#` comments (`scripts/check_comments.py`).

Respect genre and second-language false-positive boundaries. Formal specifications, API references, runbooks, compliance records, and L2 technical drafts omit first-person pronouns, limit contractions, repeat canonical domain nouns, and follow fixed layouts; that is genre precision, never proof of machine authorship. Never harm an operational contract with anecdotes, synonym swaps, or broken tables.

Separate three prose regimes: (1) short normative reference pages (API specs, CLI tables, runbooks, security/compliance records, neutral under `keep`); (2) technical articles (including long-form technical articles), explainers, engineering essays, architecture walkthroughs, and postmortems (`1,500+` words or multi-section reads), written as accessible plain-language deep explainers (`通俗深度技术科普/导读体`) that stay accessible yet scientifically rigorous for readers without strong specialist background; and (3) explicit formal scientific papers (zero contractions, colloquialisms, or chatty Q&A; third-person or formal `we`/`本文`/`本研究`), distinct from informal essays, using [references/scientific-manuscripts.md](references/scientific-manuscripts.md) only when requested. One flat manual register across a 20-to-30-minute technical read sounds machine-assembled; break lock with evidence-backed engineering candour (dead ends, sharp edges, and surprises from commit history, failed runs, benchmarks, or author notes), never fabricated war stories or fake emotion.

Load [references/scientific-manuscripts.md](references/scientific-manuscripts.md) before Pass 2 only for Regime (3) formal scientific papers.

Pick one reader (job, stage, need) and list what they bring (correct, stale, wrong). Default article readers to an intelligent non-specialist without strong domain background or prior specialist experience; never assume insider jargon. Pin their entry baseline: separate familiar general concepts, common methods, and standard baseline solutions from topic-specific concepts, formalisms, and specialized solutions earned step by step. Author samples outrank rules below (habits, never facts); else match genre. Center Regime (2) guides, walkthroughs, and explainers on the reader's operational goal and feared live fault mode, framing the tool or procedure as an actionable plan and dry-run failure simulation rather than self-congratulatory system-as-hero copy or sales CTAs.

## 3. Claim and contract

Pick the centre that fits the genre:

- Explicit formal scientific papers: scientific manuscript structure lives in [references/scientific-manuscripts.md](references/scientific-manuscripts.md) (routing, claim maps, Method/Experiments, scholarly tables/figures).
- Layer technical articles and long-form essays shallow-to-deep (short normative specs stay direct under `keep`): open on a relatable everyday or general-engineering scenario, then walk `general concepts, common methods, and standard baseline solutions -> concrete failure boundaries under real constraints -> topic-specific concepts, formal models, and specialized solutions`, earning each specialized design from a familiar remedy's failure. Formal scientific papers move from the general domain problem and known baseline remedies in Introduction/Related Work through Method rungs (`familiar baseline formulation -> concrete bottleneck -> specialized mechanism and equation`); essays and walkthroughs climb from routine remedies and failures into bespoke designs without glossary dumps.
- Essays and proposals: one arguable claim near front.
- READMEs, guides, reference pages, runbooks, docstrings: caller obligation (entry path, inputs, lifecycle order, ownership, failure behaviour, verification command).
- Fair baseline attribution: credit what common baselines and prior systems solve accurately before pinpointing the condition or invariant where they break; compare like with like on checkable axes.
- Keep caller-critical rules local (actor, timing, ownership, side effects, failure, consequence); link background to its owning doc.
- Every opening sentence stands alone with core conditions intact.

Ownership and mechanism-subtraction test: drop paragraphs transferable unchanged elsewhere; technical docs must name an input, actor, invariant, threshold, or failure belonging here rather than portable boilerplate true of any system. Cut or rewrite any scenario or anecdote surviving subtraction of the specific mechanism, invariant, or threshold, and prove a central claim with one end-to-end walked case (concrete input -> failure boundary -> state change) rather than a shallow list of interchangeable surface examples.

Make asymmetric trade-off rulings; refuse `on the one hand`, `on the other hand`, `depends on your needs`. Lead with default ruling or threshold; give rejected options only the room their cost earns.

Enforce asymmetric section depth and genuine second-guessing outside CLI/API tables; refuse a methodical rubric march giving every heading identical depth. Focus on bottlenecks, dismiss routine cases fast, and revisit, qualify, or second-guess an earlier simplification where constraints forced change.

Essays/postmortems: break the six-stage survey-paper conveyor belt (`problem -> alternatives -> theory -> implementation -> benchmarks -> conclusion`). Order chapters around how the work actually broke or converged, rejected alternatives inline at failure. Skip cosmetic header re-skinning: reorder the body material itself so proof sits where it forced the choice, not a comparison table before its failure boundary. Pin the turning-point observation where a naive baseline model or prior assumption broke first, then work backward so the opening anchors on that prior mistaken assumption before the breaking measurement (`Regime (1)` specs stay direct under `keep`; `Regime (3)` papers use `credit-before-gap` in `references/scientific-manuscripts.md`, never universal hero-journey arcs).

Use plain question- or problem-driven literal subsystem headings naming mechanism, constraint, or failure mode (`WAL checkpoint tail latency`, `Clock skew under burst replay`) rather than opaque academic noun stacks, self-grading meta-headers (`Why It Works`, `The Numbers Speak`, `Key Contributions`), or numbered novelty inventories. Skip decorative `Ours vs. Prior Work` checkmark grids; keep tables for genuinely parallel schemas, CLI flags, multi-axis datasets (`AGENTS.md`). Defer taxonomy grids behind concrete failures: never open Section 1 with a multi-row alternatives grid before a concrete failure.

## 4. Draft

- **Direct openings and hard stops.** First sentence invites the second. Ban three-beat funnel intros (broad backdrop, importance, roadmap promise) and heading echoes; open directly on actor, artifact, condition, or claim. Banning three-beat funnel intros cuts hollow throat-clearing clichés, never the conceptual ramp: open on a familiar problem or common baseline remedy rather than front-loading undefined specialist terms, custom acronyms, or parameter walls in Paragraph 1. On Regime (2) essays and postmortems, open on the prior mistaken assumption or failing baseline contrast rather than chronological preamble or `"I'm the kind of person who..."` persona hooks. Stop on the last new fact, decision, verification command, or open limit; no recap.
- **Plain intuition and micro-examples.** Explain specialized concepts in plain words or a functional mental model before naming the term or acronym. Everyday analogies introduce entry intuition only: immediately anchor each to its exact formal definition, domain/units/invariants, and where it stops holding. Pair equations and formal rules with plain-language meaning and a concrete micro-example (small numbers or step-by-step walkthrough evaluating the exact formula) so non-math readers follow inputs, logic, and outputs, plus symbol domains, units, and degenerate/boundary conditions (empty inputs, zero denominators, tie-breaking, monotonicity, idempotence, fixed-point convergence bounds).
- **Continuity, decision causality, and single-frame scenes.** Each paragraph answers the last or sets up the next; heading-only pieces are lists. In Regime (2) postmortems and walkthroughs, pair external event chronology (logs, commits, or metrics) with the falsified engineering expectation or trade-off ruling (from commits, failed runs, or incident records - never fabricated emotion or invented inner monologue). Draft complex multi-section pieces one bounded bottleneck frame at a time before macro reorganisation.
- **Specific nouns and identifiers.** Name actors, files, commands, failures directly; swap umbrella nouns (`contract`, `boundary`, `surface`, `shape`, `seam`, `gate`, `metadata`, `context`) for narrower fields. Keep identifiers, CLI flags, schemas, config keys, linked headings, and canonical technical nouns exact; never rename them during a prose pass.
- **Lexical variety and clause rebuilding.** Vary ordinary framing verbs and nouns across neighbouring sentences; carry follow-on sentences with pronouns or sub-components instead of repeating the topic keyword. Swap predictable filler verbs (`provide`, `ensure`, `facilitate`, `utilize`, `enhance`) and Latinate diction (`imperative`, `endeavour`, `aforementioned`) for plain actions. On stock phrases (`in today's`, `plays a vital role`), rebuild the entire clause around the mechanism; swapping single synonyms fails.
- **Checkable specifics and hedges.** Anchor claims (`path:line`, `@sha`, version, count, date, error string); mark unknowns `UNVERIFIED`. Cite sources; ban `experts agree`, `studies show`, unnamed citation shapes. Name actors ("I left the bad deploy in for four hours", not "the outage lasted four hours"). Ban stacked hedges inside one clause (`may potentially`, `might somewhat`, `generally tends to`); keep one modal. Checkable specifics stay necessary yet never sufficient: numbers inside lists still look machine-assembled prose, so make specifics drive selection and trade-off judgment. Avoid zero-hedge omniscience on empirical heuristics (never stacked safety-tuned hedges): state partial knowledge (not tested past a scale limit, rough cuts) plainly. Calibrate claim verbs: `prove` only for formal invariants; `demonstrate`/`outperform` for controlled multi-setting benchmarks; `observe`/`indicate` for single runs or small-`n`; explicit hypothesis markers for untested mechanisms. Substantiate `fast`/`bounded`/`deterministic`/`idempotent`/`linear` in the same passage with metric, workload, and condition. State sample sizes (`n`), controls, pre-registered thresholds, sensitivity checks, confounders, false-positive rates, and internal/external validity limits plainly. Compress homework-style equation variable keys into one clause; spend `3-5x` space on the weird bug or surprise measurement.
- **Foreground bottlenecks and failures.** Unpack multi-noun catalogues around the real bottleneck; open on failed runs or workarounds rather than claim-consequence-mitigation loops ([references/detectors-and-evidence.md](references/detectors-and-evidence.md)).
- **Abrupt section entries without bridge glue.** Cut synthetic hand-off sentences; enter the next heading abruptly on its own problem. Skip pipeline-baton clauses (`Once [upstream step] clears [gate], [next module] takes over...`, `With [X] configured...`) and gerund-relay lead-ins (`Mapping [raw input] into [alert state] starts with...`). Within each section or Method subsection, ground tension in the general concept and common engineering approach first, expose where that routine approach fails, then move to specialized notation, equations, or topic-specific solutions.
- **Sustained operational grounding.** Avoid opening-only vividness decay: never drop one hook in Paragraph 1 and turn abstract. Re-anchor middle and late sections in observable reality (log artifact mimicking a fault, field conditions where equations fray).
- **Decompression and open gaps.** After dense technical or equation clusters, add a plain-speech decompression line, link, or real debugging cost. Never invent durations, forced jokes, or intentional typos; zero-typo accuracy stays mandatory. Keep unresolved production gaps explicitly open instead of wrapping every weakness in a tidy mitigation.
- **Sentence length and syntax.** One idea per clause; "short sentence" means zero padded clauses, not uniform 15-to-22-word sentences: match cognitive load with compound conditions beside crisp 3-to-6-word turns (no three-medium-plus-one-punchline formula). Break consecutive `S-V-O` parse trees by fronting a precondition, opening with "but" or "so", or splitting at a causal turn. Vary comma placement; avoid twin participial openers or twin `-ing` tails. End on concrete noun, number, flag, or failure; cut low-surprise trailing tails (`in the long run`, `over time`, `at scale`, `across the workflow`).
- **Lists and paragraph silhouette.** Reconcile `AGENTS.md`: tables and lists for genuinely parallel records, CLI flags, parameters, and ordered procedures; continuous prose paragraphs for causal explanations, postmortems, and trade-offs (no `**Bold label:** one-sentence` chat bullets). Vary paragraph size and shape instead of uniform 3-to-5-sentence claim-support-recap blocks.
- **Operational friction and voice.** No ornamental metaphor, `crucial`, `pivotal`, or `transformative`. Keep genuine operational friction (parenthetical caveats, asymmetric edge cases). Technical articles/explainers use plain active verbs, natural contractions, direct reader orientation, and single-step clauses over academic nominalizations, staying dignified and precise: ban colloquial slang, folksy idioms, exclamation marks (`!`/`！`), editorial cheerleading, and uncalibrated vague quantifiers where exact counts or thresholds exist. Formal papers keep scholarly register (`references/scientific-manuscripts.md`). Match grammatical person to the byline on essays/postmortems: single-author pieces use `I` / `my` (Mandarin `我`), not corporate `we`; team docs keep `we`, specs stay neutral (`keep`). Informal prose uses contractions, sentence-initial "but", spoken breaks every `250-400` words (direct question, parenthetical aside, or 2-to-6-word verdict). Write plain diagram captions explaining how to read the visual.
- **Punctuation follows syntax.** Colons, parentheses, semicolons, direct questions, ASCII `-`. Avoid comma-and-period-only monotony and identical slot repeats; watch en dashes and stay inside the em-dash cap.

## 5. Revise

Fix structure and facts before polish. Assign each passage a verdict first: `keep`, `add`, `trim`, `restore`, `restructure`, or `defer` (out-of-scope strings).

1. **Preserve first.** Catalogue facts (actor, action, trigger, timing, modality, negation, exception, ownership, failure, consequence); rank: information/certainty, scope/register, voice, style. Never drop a fact to save words.
2. **HEAD vantage.** Judge current-state docs from `HEAD`: drop vanished transcript refs, drafts, review rounds, dead phase codes (`decision N`), narration, and reviewer justifications; rewrite `"used to"` regressions as present-tense counterfactuals.
3. **Outline test.** Read paragraph-first sentences in order; Test cutting each section's first sentence; drop if it echoed the heading. Verify headings tell a self-explanatory shallow-to-deep story without academic walls; audit monotonic shallow-to-deep gradient (`general concepts and common baseline solutions -> concrete failure boundaries -> topic-specific concepts and specialized solutions`), applying `restructure` to front-loaded jargon walls or Paragraph-1 parameter dumps appearing before the common baseline fails (short specs stay direct under `keep`), and check that simplifying metaphors never drop conditions, edge cases, or falsifiers. Formal papers: check `references/scientific-manuscripts.md`. Essays/postmortems: reject default six-stage survey-paper ordering, self-graded meta-headers, and numbered novelty inventories; reorder around the constraint or failure.
4. **Paragraph audit.** Each paragraph answers one question the previous raised. Break "what happened, why, result, meaning" with a counterexample, objection, or reversal. Enforce known-to-new conceptual chaining: anchor each paragraph in an established general or prior-rung concept before adding one new specialized rung. On articles/explainers, enforce `plain intuition -> concrete example -> technical term or equation` -> boundary condition or guaranteed invariant; split paragraphs introducing multiple unfamiliar concepts. Apply the mechanism-subtraction test to anecdotes, collapse interchangeable surface-example lists into one walked end-to-end case, and verify incident chronology names the falsified expectation or decision pivot. Deduplicate propositions: cut sentences restating an earlier claim. Cut paragraph-end and section-end summary blocks (`in summary`, `overall`, `taken together`).
5. **Middle third.** Put an unpredicted turn there; vary texture, break multi-section register flatline and patchwork seams with dead ends, asymmetric depth, plain-speech breathers, and open scope limits ([references/detectors-and-evidence.md](references/detectors-and-evidence.md)).
6. **Sentences.** Clear the gate (`NOT_X_BUT_Y`, with or without `it's`, plus AI-word lists) and tells it misses: staging, rhythm by rule, inflation, formatting, chat residue, wrong reader, gratuitous signposts, pivot monopolies, and encyclopedia-glue filler ([references/detectors-and-evidence.md](references/detectors-and-evidence.md)).
7. **Relation test.** Wedge "because", "although", or "so" between adjacent short sentences. If invented, merge or add the real connector.
8. **Register.** Lock register to genre. On formal scientific papers, expand contractions, strip colloquialisms, rhetorical questions, and casual `I`/`you`/`我`/`你` into third-person or `we`/`本文`, and permit formal semicolons (`references/scientific-manuscripts.md`). Technical articles, explainers, and essays/postmortems keep plain active verbs, natural contractions, and the anti-sterilization guard so a late copy-edit never sands prose into semicolon-chained academic prose (`<= 2` formal semicolons per `1,000` words), while banning colloquial slang, folksy idioms, exclamation marks (`!`/`！`), editorial cheerleading, and uncalibrated vague quantifiers where exact counts or thresholds exist; replace sustained manual flatline with evidence-backed friction. Keep short normative specs and runbooks neutral under `keep`.

Preservation list: numbers, names, dates, quotes, citations, rankings, negation, comparison target, scope, condition, time, completion, attribution. "May" stays "may"; never invent a detail or drop a real hedge.

Keep diagnostic, CLI, prompt, and test-pinned wording untouched (`defer` when tests sit outside scope). A lone hit is not an edit reason; return clean text unchanged.

- **Review/peer drafts:** report passage, change, `keep` rationale, deferred string; wait before editing.
- **Authorized writes (`automatic` vs `interactive`):** `automatic` applies edits (`add`, `trim`, `restore`, `restructure`), flagging borderline choices (`>= 2` options); `interactive` batches passages with 2-3 choices and one recommendation.

## 6. Read

Re-read as a curious reader without specialist background at `HEAD`: rewrite passages stalling on unmotivated equations, insider terms, or missing examples until a non-specialist can retell the problem, baseline failure, and specialized fix after one read. Pair that with a domain-skeptic rigor audit: zero sloppy analogies, undefined symbols, uncalibrated claim verbs, exclamation/slang drift, or overstated conclusions. Audit from Rung 1 as an informed generalist, flagging conceptual cliff jumps that leap straight into equations or bespoke constants without showing why common baseline remedies fail. Formal papers: run `references/scientific-manuscripts.md`. Flag detachable wrapper anecdotes, system-as-hero boasting, persona confession hooks, drops, early terms, late failures, or abstract nouns hiding actors. On extended reads (`15+` minutes), check register lock, noun-stack density, middle/late vividness decay, pipeline-baton openers, and dense clusters lacking decompression; read aloud.

## 7. Agents and detectors

A model handles mechanical rewrites, not your experience, numbers, mistakes, or stance. Detectors are guides, not goals: chase causes, never scores; sample hits before trusting counts.

Failure-driven progressive scaffolding (`common baseline -> concrete failure boundary -> specialized solution`) is distinct from banned three-beat funnel throat-clearing, so cutting AI funnel intros never strips the conceptual ramp. For the three axes, 28 signals, four-step provenance triage, monograph signature, and four detector architectures (`<= 20%` LLM-judge layer), load [references/detectors-and-evidence.md](references/detectors-and-evidence.md).

## 8. Gate

Run `make prose` (or `python scripts/check_prose.py --diff <base>`) before submitting, and `check_prose.py --before A --after B` after a rewrite: keep every number, identifier, URL and quote. Confirm visible-string tests when CLI, prompt or diagnostic copy changed, and run `scripts/check_comments.py` alongside Python docstrings. Never weaken a rule to pass.

## 9. Evidence

- verdict: no observed effect - full measurement design, falsifiers (through D-20261225-CEO-2), and sources live in [references/detectors-and-evidence.md](references/detectors-and-evidence.md).
- source: [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness)@9e7a0955611d0ce6ad198b8b750cbb90ee1d120b (`MIT`, accessed 2026-12-17) - `dsh-prose-standard` plus `dsh-trim-cot-leakage`; mechanism study only, clean-room implementation.

## 10. Guardrails

- Does not replace AGENTS.md, the prose gate or the red lines; if it conflicts, they win and this file is fixed.
- Never bypasses self-check, independent review, the PR or the Reviewer-only merge.
- Changing it is normal work: branch, commit in the fixed style, PR, review, merge. Never edit it on main.
