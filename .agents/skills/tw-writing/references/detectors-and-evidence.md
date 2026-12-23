# tw-writing reference - AI-detector architectures, provenance triage, and evidence

Owner: CEO. Related: [tw-writing SKILL.md](../SKILL.md)

Use this reference when evaluating AI-detector flags, auditing multi-architecture detector exposure, or checking `tw-writing` measurement design, falsifiers, and provenance.

## 1. Classifier axes and 28 signal mechanisms

Detectors combine three measurement axes: predictability (token/span perplexity), variation (burstiness, parse-tree, clause-length, paragraph-shape spread), and countable style markers (contractions, hedges, pronouns, connectors, bullet ratio, punctuation, names, numbers). These 28 signal mechanisms explain why single-word synonym paraphrasers fail: they leave fixed multi-word blocks, parse templates, connector monopolies, and low detail density untouched.

| Group (count) | Axis | Signal mechanisms | Fix or boundary |
|---|---|---|---|
| Vocabulary and word choice (5) | Predictability | Narrow diversity; repeated topic keyword; default words; fixed blocks; boilerplate | Vary framing; keep identifiers; rebuild canned spans; add repo facts |
| Sentence structure and rhythm (6) | Variation | Flat length; `S-V-O` repeats; uniform cadence; weak tails; uniform 3-to-5-sentence shapes; narrow punctuation | Fit load; vary entry/punctuation; trim tails; vary paragraph shape |
| Flow, transitions and layout (5) | Predictability, Variation, Style | Extra signposts; connector monopoly; echo lead-ins; smooth transitions; bold-label bullets | Strip signposts, rotate pivots; open concrete; reserve lists (`AGENTS.md`) |
| Repetition and template shapes (5) | Predictability, Style | Claim repeats; summaries; heading echoes; three-beat intros; recap endings | Deduplicate; cut recaps; drop echoes; stop on last fact |
| Tone, stance and evidence (7) | Style | Uniform register/Latinate; over-sanded polish; no actor; sparse specifics; fence-sitting; stacked hedges; unnamed cites | Highest false-positive risk on formal specs, academic prose, L2; require specifics, one hedge, ruling first |

## 2. Four-step provenance-first triage and four detector architectures

Apply this four-step provenance-first triage whenever a detector flags a deliverable:

1. **Read the score as statistical probability.** Vendor weights are hidden, thresholds unstandardized, and vendors disagree. Never treat a percentage as proof of authorship.
2. **Filter genre and second-language false positives first.** Apply `keep` wherever formal specs, API contracts, runbooks, formal scientific publications (technical articles using zero contractions, third-person or `we`/`本文`, formal semicolons, and manuscript sections), house templates, or careful second-language prose require that pattern. Never degrade a scientific paper with colloquial chatter to chase scores.
3. **Repair genuine gaps with substance.** Fix generic claims, stacked hedges, flat boilerplate, missing specifics, and mechanical transitions with checkable specifics, named actors, ruling-first stance, and clause variation. Never game scores with padding, fake roughness, or synonym-swapped identifiers.
4. **Rank provenance above classifiers.** Version history in git commits, task worktrees, draft diffs, review packets, raw command outputs, and primary notes outrank any detector output.

Watch for the grounded technical-monograph signature: real metrics, versions, and named authors still trigger flags when macro-level composition stays uniform (packed noun stacks, claim-consequence-mitigation loops, frictionless transitions, symmetric rubric coverage, zero informal phrasing, zero candid hedges). Apply Step 2 (`keep` on short normative specs and runbooks) when neutral uniformity fits the genre. On long-form technical articles, apply Step 3 by unpacking noun stacks, breaking triads, cutting bridge glue, introducing asymmetric section depth, and surfacing real friction plus single-bound epistemic candour without fake rough edges. Authentic open engineering gaps still get outweighed inside a six-stage survey-paper arc, pipeline-baton openers, self-graded novelty headers, reflexive checkmark grids, opening-only vividness decay, and unpaced jargon density. Failure-driven progressive scaffolding (`common baseline -> concrete failure boundary -> specialized solution`) is distinct from banned three-beat funnel throat-clearing, so cutting AI funnel intros never strips the conceptual ramp.

Dual-layer span critics pair document likelihood with phrase-level rewrite pairs calibrated on organic prose (`40+` words minimum) against ChatGPT, Claude, and Gemini outputs, catching local `40-120`-word windows holding DevRel hooks, personified math, inanimate-agency chains, `, while` seesaws, or constant dumps. Together, three detector architectures cover distinct modes: per-sentence highlighters (`80+` words) score sentences alone; dual-layer critics (`40+` words) flag `40-120`-word clusters; and `512`-token sliding-window classifiers (`256`-token stride) apply CRF tokenwise decoding to catch `>15%` mixed-authorship switches plus anti-humanizer probes across `20+` languages. A fourth holistic LLM-as-a-judge layer (`<= 20%` green band) grades byline-pronoun match, spoken register breaks, caption and reference humanness, and copy-edit sterilization across the whole page; scope its conversational markers (single-author `I`/`my`, spoken breaks, semicolon cap) strictly to informal essays and posts, never to formal scientific technical articles.

## 3. Evidence, falsifiers, and sources

- verdict: no observed effect - not yet measured; the skill shipped with the memory records and always-on trigger, so any effect is confounded until a controlled before/after set runs. Falsifiers: D-20261210-CEO-5, D-20261211-CEO, D-20261212-CEO, D-20261217-CEO-3, D-20261222-TechnicalWriter, D-20261222-TechnicalWriter-2, D-20261222-TechnicalWriter-3, D-20261222-TechnicalWriter-4, D-20261222-TechnicalWriter-5, D-20261222-TechnicalWriter-6, D-20261223-TechnicalWriter, D-20261223-TechnicalWriter-2, D-20261223-TechnicalWriter-3, D-20261223-TechnicalWriter-4.
- measurement design: matched pairs - same topic and facts, aligned length, one source per pair, results kept separate per source; a corpus-level finding is not a significance test on one draft.
- baseline: check_prose STRONG families, NOT_X_BUT_Y and conclusion colon, plus the AGENTS.md writing standard at e84432b6.
- previous description (pre-M62): "Use when writing any prose deliverable - an article, README, guide, doc, report, release note, PR body or long answer: pick one reader, close their context gap, make one arguable claim, cut fluff, and revise by reorganising. Pairs with the prose gate, never replaces it."
- source: [Addy Osmani on X](https://x.com/addyosmani/status/2130198795678015606) - accessed 2026-12-10 (mechanism only).
- source: de-AI-flavor writing set pinned 2026-12-11 - humanizer@a32f2440 (MIT), Humanizer-zh@f4518a8e (MIT), stop-slop@8da1f030 (MIT), shuorenhua@dede75a3 (MIT), nuwa-skill@f6bd92f9 (MIT), De-AI-Prompt-Enhancer@59eafed6 (no licence, public docs only) - mechanism study only, no copied expression.
- source: [Lieflat Less AI Tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone)@fe77df00 - accessed 2026-12-12 (CC BY-NC 4.0, mechanism only).
- source: [deepseek-ai/deepseek-harness](https://github.com/deepseek-ai/deepseek-harness)@9e7a0955611d0ce6ad198b8b750cbb90ee1d120b (`MIT`, accessed 2026-12-17) - `dsh-prose-standard` plus `dsh-trim-cot-leakage`; mechanism study only, clean-room implementation.
- source: [Clever AI Humanizer - Why AI Detectors Flag Text: 28 Reasons Explained](https://cleverhumanizer.ai/ai-detection-reasons) (CleverFiles Inc, updated 2026-09-01, accessed 2026-12-22) - 3 axes, 28 mechanisms, false-positive boundaries, provenance-first triage.
- source: long-form technical-monograph diagnostic (intake P-0007, analyzed 2026-12-22) - seven macro-composition mechanisms; clean-room only.
- source: practitioner deep-dive diagnostic (intake P-0008, analyzed 2026-12-22) - five macro-arc and pacing mechanisms; clean-room only.
- source: [YouScan AI Detector](https://youscan.io/ai-detector/) - accessed 2026-12-22 (dual-layer critique, `40`-word min; clean-room only).
- source: [Clever AI Detector](https://cleverhumanizer.ai/ai-detector), [ZeroGPT](https://www.zerogpt.com/) (`DeepAnalyse`), [HumanizeAI.pro Detector](https://www.humanizeai.pro/detector) - accessed 2026-12-22 (per-sentence highlighters; clean-room only).
- source: [Pangram](https://www.pangram.com/), [DAMAGE](https://arxiv.org/abs/2501.03437), [Pangram 4 Technical Report](https://arxiv.org/abs/2607.27183) - accessed 2026-12-22 (`512`-token window, `256`-stride CRF, `>15%` switches, `20+` languages; clean-room only).
- source: formal scientific-publication standard for technical articles (intake P-0013, codified 2026-12-23) - three-way split, manuscript structure, scholarly register, peer-reviewer pass, Step 2 academic `keep`.
- source: [gulucaptain/Best-Paper-Writing-Skill](https://github.com/gulucaptain/Best-Paper-Writing-Skill)@f10ba78efb1f9b6c79799acd884e73ef4d4e1145 (`CC BY 4.0`, accessed 2026-12-23) and base workflow [Master-cai/Research-Paper-Writing-Skills](https://github.com/Master-cai/Research-Paper-Writing-Skills) (`MIT`, accessed 2026-12-23) - mechanism study only (`K-0009`..`K-0011`), third-party exemplar quotes excluded, zero copied expression.
- source: progressive shallow-to-deep exposition standard (intake P-0015, codified 2026-12-23) - failure-driven ladder from general concepts, common methods, and baseline solutions to topic-specific concepts, formalisms, and specialized solutions across technical articles and long-form essays; short normative specs kept direct under `keep`.
- source: Antigravity 24,000-byte progressive-disclosure split and harness deployment (intake P-0016, codified 2026-12-23) - main SKILL.md kept below 24,000 body bytes with on-demand scientific-manuscripts.md and detectors-and-evidence.md references.
