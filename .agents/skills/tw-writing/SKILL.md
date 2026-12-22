---
name: tw-writing
description: "Use when writing any prose deliverable - an article, README, guide, doc, report, release note, PR body or long answer: pick one reader, close their context gap, make one arguable claim, cut fluff, and revise by reorganising. Pairs with the prose gate, never replaces it."
kind: workflow
---

# tw-writing - one reader, one claim, revise by reorganising

Owner: CEO
Related: [AGENTS.md](../../../AGENTS.md), [prose gate](../../../scripts/check_prose.py)

## 1. What it is

Five passes over one reader and one centre, bounded by the prose gate and verification rules. The gate catches surface tells; this skill governs scope, completeness, structure, revision and wording judgement.

| Pass | Question | Done when |
|---|---|---|
| Reader | Who exactly is this for, and what do they bring? | one named reader; scope, exclusions, genre exemptions, correct, stale and missing context pinned |
| Claim | What centre governs this genre? | articles carry one arguable claim and ruling; READMEs and runbooks state the caller/operator contract |
| Draft | Does each paragraph answer the last or set up the next? | opening sentence stands alone; local contract facts kept, rationale linked; syntax and detail follow load |
| Revise | What must survive, what is missing, what goes, what resets? | structure fixed; all six verdicts (`add`, `restore`, `keep`, `trim`, `restructure`, `defer`) weighed; deduplication, signpost audit, preservation and `HEAD` checks clean |
| Read | Where does that reader lose the thread or hit session residue? | attention drops fixed; concrete nouns verified; read-aloud clean |

## 2. Scope, exclusions and Reader

State an explicit scope before auditing or editing prose; when none is named, report the missing input instead of scanning an entire repository unasked. Keep these workspace boundaries intact:

- Append-only and frozen ledgers stay untouched unless fixing an explicit defect: `docs/Team/Archive.md` entries and accepted history in `docs/Team/Decisions.md`.
- Generated deliverables are edited at their owning source and re-rendered, never patched by hand: `docs/Team/Board.md`, `docs/Team/AuditManifest.json`, and rendered `AGENTS.md` blocks driven by `templates/AGENTS.md`.
- Exclude vendored copies and historical snapshots when auditing current-state documentation.
- Code documentation in Python lives in docstrings and Markdown pages, never explanatory `#` comments, because `scripts/check_comments.py` fails on explanatory hash commentary.

Respect genre and second-language false-positive boundaries. Formal specifications, API references, runbooks, security/compliance records, and second-language technical drafts routinely omit first-person pronouns, limit contractions, repeat canonical domain nouns, hedge genuine uncertainty, and follow fixed house layouts. Those patterns are genre compliance or careful second-language precision, never proof of machine authorship. Do not damage an operational contract or formal specification by injecting chatty anecdotes, casual contractions, synonym-swapped domain terms, or broken parameter tables merely to shift stylistic counts.

Choose one reader you can see in your head: a job, a stage of life, a need. A piece for everyone softens every choice and helps no one at either extreme.

List what they bring: what is correct, what is stale, what is a misconception. What they bring and what they need are two different lists, and the gap between them is the piece. The common first-draft failure is jumping from the question you want to answer straight to the answer, skipping what the reader already knows.

When the author gives you a sample of their writing, read it before planning: sentence length, word choice, punctuation, how they open, how they move between ideas. The sample outranks every rule below - borrow the habits, never its experiences, numbers or opinions. With no sample, match the genre: a blog keeps humour and first person, a reference page stays neutral.

## 3. Claim and contract

Pick the centre that fits the genre:

- For essays, articles and proposals, state one arguable claim near the front. If nobody could reasonably disagree, it is a topic rather than a claim.
- For READMEs, guides, reference pages, runbooks and docstrings, state the full caller or operator obligation instead of manufacturing an opinion: supported entry path, inputs, timing or lifecycle order, ownership handoff, failure behaviour and observable verification command. Keep maintainer traps and real limitations there, and leave internal cleanup queues in tasks rather than user documentation.
- State the caller-critical rule locally (who acts, timing and order, role ownership, side effects, failure behaviour and downstream consequence), and link extended background and design history to its single canonical doc so duplication never drifts.
- Make every opening sentence or index description extracted by tables and skill catalogs stand alone with its core conditions and boundaries intact.

Ownership and portability test for every paragraph: in an essay, ask whether the paragraph could sit unchanged inside someone else's piece on the same topic; in technical documentation, ask whether a descriptive sentence names an input, actor, invariant, threshold, or failure mode belonging to this codebase rather than portable boilerplate true of any system. If the sentence travels unchanged, cut it down to what only this work supports - a number you measured, a story only you lived, a counterpoint, a belief you changed, or a concrete file and failure condition. An all-fluff draft is a content problem: get more material or write a shorter piece.

Make asymmetric trade-off rulings instead of staging artificial balance. Refuse symmetric fence-sitting frames such as `on the one hand`, `on the other hand`, or `depends on your needs` that give unequal options identical space and close unresolved. Put the default ruling or switching threshold up front, then allocate rejected alternatives only the room their real cost, constraint, or counter-case earns.

## 4. Draft

- **Direct openings and hard stops.** First sentence invites the second: a startling fact, a scene, a number, a claim, a question, or a self-contained contract summary. Ban three-beat funnel intros (broad backdrop, why the subject matters, roadmap promise) and never echo a heading or prompt in a section's opening line; open directly on actor, artifact, condition, or claim. Stop on the last new fact, decision, verification command, or open limit without a closing recap or future-looking platitude. The recap of things to avoid and the manufactured quotable ending are the two usual bad endings; return to a concrete point and stop.
- **Continuity without fake glue.** Each paragraph justifies the next: it answers the previous question or sets up the next one. Cover the rest and guess what comes next; if the headings carry the structure, you wrote a list.
- **Specific nouns vs invariant identifiers.** Specific over general, definite over vague, concrete over abstract. Name actors, files, commands and failure cases directly; interrogate umbrella nouns such as `contract`, `boundary`, `surface`, `shape`, `seam`, `gate`, `metadata` or `context` in place, keeping them when they name the exact rule or trust split and replacing them when a narrower field, file, flag or check is clearer. Keep code identifiers, CLI flags, schemas, config keys, linked headings, and defined domain terms exact; never rename public APIs, symbols, or canonical technical nouns during a prose pass just to vary wording.
- **Lexical variety and clause rebuilding.** Vary ordinary framing verbs and nouns across neighbouring sentences instead of repeating one safe word. After introducing a paragraph's topic noun, carry follow-on sentences with pronouns, named sub-components, or direct clauses instead of echoing the topic keyword in every line. Replace predictable filler verbs (`provide`, `ensure`, `facilitate`, `utilize`, `enhance`) and stiff Latinate diction (`imperative`, `endeavour`, `aforementioned`) with plain actions and observable states, mixing plain speech on the main point with exact technical wording on qualifications where the genre allows. When a stock multi-word phrase creeps in (for instance, `in today's`; `plays a vital role`), rebuild the entire clause around the concrete mechanism; swapping single synonyms inside a canned frame leaves the template intact.
- **Checkable detail density and single-bound qualification.** Anchor claims with checkable specifics from the work (`path:line`, `@sha`, version, count, date, error string). When a figure is unmeasured, state the exact boundary or mark `UNVERIFIED` rather than inventing specifics to look concrete. Cite the source or own the opinion. No `experts agree`, `studies show`, or unnamed citation shapes. When a person acted, name them and the reason: "I left the bad deploy in for four hours", not "the outage lasted four hours". When no person is nameable, address the reader as "you". Ban stacked hedges inside one clause (`may potentially`, `might somewhat`, `generally tends to`); keep at most one real epistemic modal ("May" stays "may") or replace double-hedging with the explicit condition where the claim holds.
- **Load-bearing sentence length and syntax variety.** Plain word, short sentence, one idea. Here "short sentence" means zero padded clauses, not a flat band of uniform 15-to-22-word sentences. Let length follow cognitive load: pair a multi-clause sentence holding a compound condition with a crisp 3-to-6-word factual turn, without turning that contrast into a mechanical three-medium-plus-one-punchline formula. Break consecutive `S-V-O` parse trees by fronting a precondition, opening with "but" or "so", or splitting at a causal turn. Vary internal clause lengths and comma placement so neighbouring sentences never share twin participial openers or twin `-ing` tails. Land sentences on the concrete noun, number, flag, or failure state, cutting low-surprise trailing tails (`in the long run`, `over time`, `at scale`, `across the workflow`) whenever the sentence holds without its closing words.
- **Lists vs prose and paragraph silhouette.** Reconcile `AGENTS.md` formatting with prose rhythm: use tables and lists for genuinely parallel records, CLI flags, parameters, and ordered procedures, and write continuous prose paragraphs for causal explanations, postmortems, and trade-offs rather than shattering ordinary prose into `**Bold label:** one-sentence` chat bullets. Let material dictate paragraph size and shape - a one-sentence constraint pivot beside a longer paragraph unpacking a lopsided exception - instead of uniform 3-to-5-sentence claim-support-recap blocks.
- **Operational friction and voice.** No ornamental metaphor; no `crucial`, `pivotal`, `transformative` - say what happens and let the reader judge importance. Take a stance, disclose bias and doubt, then answer the strongest counterargument or concede it. Keep genuine operational friction (parenthetical caveats, asymmetric edge cases, abrupt scale shifts) without sanding every transition smooth. Write like you speak where the genre invites it: contractions, sentence-initial "but", first person. No performance: no pretend expertise, no pretend modesty, no forced roughness (no fake typos, slang, or manufactured choppiness).
- **Punctuation follows syntax.** Use colons, parentheses, semicolons, direct questions, and ASCII `-` where meaning calls for them, avoiding both comma-and-period-only monotony and dropping a dash or colon into the identical slot in every paragraph. Watch smart quotes or padded en dashes when plain ASCII matches the repo house style, and stay within the prose gate's em-dash cap.

## 5. Revise

Fix structure and missing facts before polishing wording. Assign every passage an explicit edit verdict before touching phrasing: `keep` leaves accurate text intact, `add` supplies an omitted clause, `trim` strips filler after facts verify, `restore` puts dropped constraints back, `restructure` fixes section order, and `defer` leaves out-of-scope strings untouched. Work down this list:

1. **Preserve first.** Catalogue every factual clause first (actor, action, trigger, timing and sequence, modality, negative guarantee, exception, role ownership, failure mode and caller consequence), then rank conflicts: information and certainty first, then the user's scope and register, then the author's voice, then expression fixes. A pattern hit never outranks a fact, and fewer words without every fact intact is a defect.
2. **HEAD vantage.** Judge current-state pages, docstrings and skill text from `HEAD` alone: remove references to vanished chat transcripts, uncommitted drafts, review rounds or dead phase codes (`decision N`), delete control-flow step narration and reviewer-addressed self-justifications, and rewrite past-state `"used to"` regressions on reference pages as present-tense counterfactuals (keep recorded task and decision citations in archives, decisions and postmortems where history belongs).
3. **Outline test.** Read the first sentence of every paragraph in sequence. If they form a clean summary, the text is an outline with paragraphs attached - rewrite the structure, not the wording. Test cutting each section's first sentence; if the section holds without it, it merely echoed the heading.
4. **Paragraph audit.** Each paragraph answers one question the previous one raised. The sequence "what happened, why, result, meaning" is a machine order; break it with a real counterexample, an objection that stands, or a reversal of your own earlier point. Deduplicate propositions: cut any sentence restating an earlier claim in fresh words without adding a constraint, number, or counterexample. Delete paragraph-end and section-end summary blocks (`in summary`, `overall`, `taken together`) whose content already sits above.
5. **Middle third.** Put something the opening did not predict there, and change the texture between neighbouring paragraphs.
6. **Sentences.** Clear the gate's families (`NOT_X_BUT_Y`, including the variant with no leading `it's`, and the AI-word lists), then the tells it cannot match: staging, rhythm by rule, inflation, formatting, chat residue, wrong reader. Strip gratuitous sentence-initial conjunctive signposts (`moreover`, `furthermore`, `additionally`, `consequently`, `therefore`) and put one back only when removing it changes the logical relation. Audit pivot words across the whole page so no single contrast marker (`however`, `instead`, `in practice`) monopolizes every turn.
7. **Relation test.** Wedge "because", "although" or "so" between two adjacent short sentences. If you must invent the relation, there is none - merge the pair or add the real connector.
8. **Register.** Drop web-speak and lecture tone, then put the author's edge back. After the cuts, restore the life you trimmed by accident - the quip, the picture.

The preservation list: numbers, names, dates, quotes, citations, rankings, negation, the thing compared, scope, condition, time, completion, attribution. "May" stays "may", a plan stays a plan, correlation does not become cause. When a detail is missing, ask for it or write a plainer sentence - never invent one to look concrete. Keep a hedge only when the doubt is real; an uneasy hedge goes.

Treat diagnostic, CLI, prompt and test-pinned wording as executable behaviour: keep wording untouched and `defer` the fix when owning behaviour tests or snapshots sit outside the authorised edit scope.

A lone pattern hit is not an edit reason. Quotations, titles, proper names, a device used on purpose and an informal register stay. When nothing is wrong, return the text unchanged; that is a result, not a failure to work.

Separate write authority from question mode across two tracks:

- **Review and peer-draft audits:** report each located passage, proposed change, deliberate `keep` rationale and deferred visible string before applying edits; wait for acceptance on peer-owned drafts, then land the smallest accepted diff and run the preservation check.
- **Authorized write tasks (`automatic` vs `interactive`):** `automatic` is the default - apply clear proposition-preserving edits (`add`, `trim`, `restore`, `restructure`) directly and flag genuine borderline choices (`>= 2` options that both preserve every clause while trading off accepted rules) without diluting facts. With `interactive` calibration requested, batch similar borderline passages under one shared rule, offer two or three serious choices (never throwaway distractors) with one recommendation and its factual difference, then propagate that choice across every matching passage in scope.

## 6. Read

Re-read as the named reader at `HEAD`, not as the author. Mark where attention drops, where a term arrives before the reader needs it, where a failure condition sits too late, or where an abstract noun hides the concrete actor or command. Fix the paragraph around the main point instead of patching the flagged phrase. Then read it aloud: the ear catches a dragging paragraph, a clause out of breath, three sentences with one shape.

## 7. Agents and detectors

A model is good at the mechanical rewrite: less formal, deeper expert, simplified English. It cannot supply your experience, your measured numbers, what you got wrong, or the belief you defend in public. Use it for ideation, adversarial editing and technical review; keep the human material.

When an agent drafted the text, an AI-text detector is a guide, not the goal. Chase the causes it points at, never the score alone; a clean score with no perspective is still empty. A detector score is not a target, and expanding the text to lower it changes what the text says. Read a sample of a detector's hits before trusting its frequency: a regex matches surface form, not meaning.

Detectors combine three measurement axes: predictability (token and span perplexity), variation (burstiness, parse-tree, clause-length, and paragraph-shape spread), and countable style markers (contractions, hedges, pronouns, connectors, bullet ratio, punctuation variety, proper names, and numbers). The table groups all 28 signal mechanisms behind those axes; single-word synonym paraphrasers fail because they swap tokens while leaving fixed multi-word blocks, parse templates, connector monopolies, and low detail density untouched.

| Group (count) | Axis | Signal mechanisms | Fix or false-positive boundary |
|---|---|---|---|
| Vocabulary and word choice (5) | Predictability | Narrow lexical diversity; repeated topic keyword; high-probability default words; fixed multi-word phrase blocks; topic-agnostic boilerplate | Vary framing words only; keep canonical technical identifiers exact; rebuild canned spans from scratch; demand codebase-specific facts |
| Sentence structure and rhythm (6) | Variation | Flat sentence length; repeated `S-V-O` parse trees; uniform clause-length and comma cadence; low-surprise trailing tails; uniform 3-to-5-sentence paragraph shapes; narrow or identical-slot punctuation | Match length to cognitive load; vary clause entry and punctuation; trim trailing tails; let exceptions shape paragraph size |
| Flow, transitions and layout (5) | Predictability, Variation, Style counts | Excessive sentence-initial signposts; single-connector monopoly across turns; heading-echo or template paragraph lead-ins; frictionless semantic transitions; prose shattered into parallel bold-label bullets | Strip gratuitous signposts and rotate contrast markers; open on the concrete noun; keep real caveats; reserve lists for parallel items (`AGENTS.md`) |
| Repetition and template shapes (5) | Predictability, Style counts | Meaning-level claim repetition; recurring paragraph or section summaries; heading or prompt restatement; three-beat funnel intros; recap-plus-future conclusions | Deduplicate claims; delete redundant recaps; test cutting section openers; stop on the last new fact, decision, or limit |
| Tone, stance and evidence (7) | Style counts | Unbroken formal register and Latinate diction; over-sanded uniform polish; absent actor or stance; sparse checkable specifics; symmetric equal-weight fence-sitting; stacked clause hedges; unnamed citation shapes | Highest false-positive risk on formal specs, academic prose, and second-language drafts; require specifics, named actors, one real hedge, and ruling-first trade-offs where genre permits |

Work through this four-step provenance-first triage when a detector flags a deliverable:

1. **Read the score as statistical probability.** Vendor weights are hidden, thresholds are unstandardized, individual clues carry low weight, clusters shift scores, and vendors disagree on identical prose. Never treat a percentage as proof of authorship.
2. **Filter genre and second-language false positives first.** Check each flagged reason directly against the document text. Apply `keep` wherever formal specs, API contracts, runbooks, house templates, or careful second-language prose require that pattern and every factual clause is exact.
3. **Repair genuine gaps with substance.** Where a real weakness sits (generic claims, stacked hedges, flat boilerplate, missing specifics, mechanical transitions), fix it with checkable specifics, named actors, ruling-first stance, and load-bearing clause variation. Never game scores with padding, fake roughness, or synonym-swapped technical identifiers.
4. **Rank provenance above classifiers.** Version history in git commits, task worktrees, draft diffs, review packets, raw command outputs, and primary notes outrank any detector output as the authoritative record of authorship and engineering work.

## 8. Gate

Run `make prose` (or `python scripts/check_prose.py --diff <base>`) before submitting, and `check_prose.py --before A --after B` after a rewrite: a rewrite keeps every number, identifier, URL and quote. Confirm visible-string test coverage when CLI, prompt or diagnostic copy changed, and run `scripts/check_comments.py` alongside Python docstring updates. Never weaken a rule to pass; fix the sentence.

## 9. Evidence

- verdict: no observed effect - not yet measured; the skill shipped with the memory records and the always-on trigger, so any effect is confounded until a controlled before/after set runs. Falsifiers: D-20261210-CEO-5, D-20261211-CEO, D-20261212-CEO, D-20261217-CEO-3, D-20261222-TechnicalWriter.
- measurement design for the controlled set: matched pairs - same topic and facts, aligned length, one source per pair, results kept separate per source; a corpus-level finding is not a significance test on one draft.
- baseline: check_prose STRONG families, NOT_X_BUT_Y and conclusion colon, plus the AGENTS.md writing standard at e84432b6.
- source: [Addy Osmani on X](https://x.com/addyosmani/status/2130198795678015606) - accessed 2026-12-10 (mechanism only; measured word-run overlap with the source is in the review record).
- source: de-AI-flavor writing set pinned 2026-12-11 - humanizer@a32f2440 (MIT), Humanizer-zh@f4518a8e (MIT), stop-slop@8da1f030 (MIT), shuorenhua@dede75a3 (MIT), nuwa-skill@f6bd92f9 (MIT), De-AI-Prompt-Enhancer@59eafed6 (no licence, public docs only) - mechanism study only, no copied expression.
- source: [Lieflat Less AI Tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone)@fe77df00 - accessed 2026-12-12 (CC BY-NC 4.0, mechanism only).
- source: [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness)@9e7a0955611d0ce6ad198b8b750cbb90ee1d120b (`MIT`, accessed 2026-12-17) - `dsh-prose-standard` (skill spec, distilled examples, concrete-prose note) plus its `dsh-trim-cot-leakage` sibling boundary; mechanism study only, clean-room implementation.
- source: [Clever AI Humanizer - Why AI Detectors Flag Text: 28 Reasons Explained](https://cleverhumanizer.ai/ai-detection-reasons) (CleverFiles Inc, updated 2026-09-01, proprietary public reference, accessed 2026-12-22) - three classifier measurement axes, 28 signal mechanisms across five groups, genre and second-language false-positive boundaries, and four-step provenance-first triage; mechanism study only, zero copied expression.

## 10. Guardrails

- Does not replace AGENTS.md, the prose gate or the red lines; if it conflicts, they win and this file is fixed.
- Never bypasses self-check, independent review, the PR or the Reviewer-only merge.
- Changing it is normal work: branch, commit in the fixed style, PR, review, merge. Never edit it on main.
