# tw-writing reference - formal scientific manuscripts and award-paper craft

Owner: CEO. Related: [tw-writing SKILL.md](../SKILL.md)

Use this reference before Pass 2 only when explicitly writing Regime (3) formal scientific papers, peer-reviewed publications, or academic manuscripts (never for general technical articles or accessible explainers, which stay plain-language yet scientifically rigorous in [tw-writing SKILL.md](../SKILL.md)).

## 1. Contribution routing, claim map, and front matter

- Route scientific articles by contribution class (method, new capability, empirical scaling/law, re-examination, mechanism analysis, theory/bound, dataset/platform resource, physical measurement) and tension (trade-off, baseline failure, prohibitive naive-fix cost, simplifying observation, field shift).
- Build a claim-to-evidence map (`claim -> method subsection -> table/figure -> ablation`). Keep empirical verbs on five rungs: `prove` (proofs), `demonstrate`/`outperform` (multi-benchmark), `reduce`/`drive` (ablations), `observe`/`indicate` (single-setting), `likely because` (untested). Tier numbers by placement: headline (abstract/intro), supporting (intro), table-only (experiments).
- Follow credit-before-gap in front matter: credit prior work and describe the blamed component before failure, technical root cause, and condition. State insight directly as problem observation (never `"key insight"` formulas or hypothesis downgrades), coin a reusable handle distinct from module names, contrast 1-2 closest works on one checkable difference, and map one claim per paragraph.
- Keep limitations, failures, and defensive qualifiers out of Abstract/Introduction by folding scope inside positive claims; reserve failures for Limitations and Threats to Validity.

## 2. Method, Experiments, and Figures

- Chain Method causally: `need / residual problem -> mechanism and equation -> guaranteed property` (explicit baseline delta, ruled-out naive fix, each symbol defined once, hyperparameters and results deferred to Experiments). Move from familiar baseline formulation through concrete bottleneck to the specialized mechanism and equation.
- Structure Experiments around one-time setup/fairness, claim-first paragraphs citing tables inline (no `"Table X shows"`/`"Table X reports"` subjects) with mechanism reasons, 1-to-1 question-driven ablations named by change, and concrete Limitations.
- Plan one claim per figure; route Figure 1 to the tension (diagnosis, contrast schematic, capability gallery, scaling/reversal plot, concept, resource). Match box names, symbols, and color roles across diagrams, plots, and equations. Never fabricate curves/renders (mark unrun evidence `UNVERIFIED`, never ship `[TODO]`). Lead captions with a takeaway sentence, then panels, encodings, and conditions.

## 3. Scholarly register, cadence, and sentence bans

- Maintain scholarly register: zero contractions, colloquialisms, chatty rhetorical questions, exclamations, or casual `I`/`my`/`you`/`your`/`我`/`你`; use third-person or formal `we`/`our` (`本文`/`本研究`), allow formal semicolons, define symbols at first use, and pair scholarly takeaway-first `<figcaption>` captions with unannotated citations.
- Scientific prose uses two-sided rhythm: ~20-24-word relational sentences (`because`, `while`, `by`, `which`, old-to-new echo), 2-4 crisp `<= 12`-word pivots, zero `3+` choppy `< 15`-word runs, split `> 40`-word run-ons, zero participial tails (`, making`, `, enabling`, `, allowing`, `, extending`), zero prose punctuation dashes (use colons/commas/semicolons/parentheses; numeric ranges/compound hyphens allowed), and at most one aphorism.
- Substantiate `novel`, `efficient`, `fast`, `scalable`, `state-of-the-art`, `significantly`, and `first` in the same sentence with mechanism, metric, delta/test, or scope.
- Compare like with like (never `"Unlike X, we"`), ban `"although ... but"`, and drop workflow traces (`"supplied evaluation"`, `"provided results"`, `"according to the input"`).

## 4. Scientific outline and peer-reviewer read checklist

- Outline audit: verify scientific manuscript order (formal abstract or problem formulation, cited related work, formal mathematical methodology and notation, experimental validation, uncertainty, ablations, limitations, threats to validity, unannotated bibliography) under scholarly headings, claim-to-evidence alignment map (one paragraph per claim in the introduction, contributions never duplicate results, zero front-matter disclaimers, every method claim backed by subsection/table/figure/ablation), diagram-to-equation symbol identity, and takeaway-first captions. Keep native academic phrasing (`书面学术语体` on formal scientific papers).
- Read pass: read as a peer reviewer auditing symbol definitions, citations, reproducibility, uncertainty bounds, threats to validity, zero contractions/colloquialisms, zero participial tails or dashes, zero table-subject openers/workflow traces, takeaway-first captions, and varied cadence.
