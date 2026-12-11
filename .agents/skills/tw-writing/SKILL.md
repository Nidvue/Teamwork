---
name: tw-writing
description: "Use when writing any prose deliverable - an article, README, guide, doc, report, release note, PR body or long answer: pick one reader, close their context gap, make one arguable claim, cut fluff, and revise by reorganising. Pairs with the prose gate, never replaces it."
kind: workflow
---

# tw-writing - one reader, one claim, revise by reorganising

Owner: CEO
Related: [AGENTS.md](../../../AGENTS.md), [prose gate](../../../scripts/check_prose.py)

## 1. What it is

Four passes over one claim, for one reader. The prose gate catches the surface tells; this skill covers the decisions before and after the gate.

| Pass | Question | Done when |
|---|---|---|
| Reader | Who exactly is this for, and what do they bring? | one named reader; their correct, stale and missing context written down |
| Claim | What one sentence should they leave with, and can it be argued with? | one arguable claim, stated near the start |
| Draft | Does each paragraph answer the last or set up the next? | first sentence earns the second; headings are not carrying the structure |
| Revise | What can go, and what must come back? | paste test, relation test and read-aloud all clean |

## 2. Reader

Choose one reader you can see in your head: a job, a stage of life, a need. A piece for everyone softens every choice and helps no one at either extreme.

List what they bring: what is correct, what is stale, what is a misconception. What they bring and what they need are two different lists, and the gap between them is the piece. The common first-draft failure is jumping from the question you want to answer straight to the answer, skipping what the reader already knows.

## 3. Claim

State the centre in one sentence, early. A topic invites you to empty your notes and wander; a claim makes you argue. If nobody could reasonably disagree, it is a subject, not a claim.

Ownership test for every paragraph: could it be pasted into someone else's article on the same topic? If yes, cut it down to what only you have - a number you measured, a story only you lived, a counterpoint, a belief you changed. An all-fluff draft is a content problem: get more material or write a shorter piece.

## 4. Draft

- First sentence invites the second: a startling fact, a scene, a number, a claim, a question. Not a definition, not a statement of intent.
- Each paragraph justifies the next: it answers the previous question or sets up the next one. Cover the rest and guess what comes next; if the headings carry the structure, you wrote a list.
- Specific over general, definite over vague, concrete over abstract.
- Cite the source or own the opinion. No `experts agree`. When a person acted, name them and the reason: "I left the bad deploy in for four hours", not "the outage lasted four hours". When no person is nameable, address the reader as "you".
- Plain word, short sentence, one idea. No ornamental metaphor; no `crucial`, `pivotal`, `transformative` - say what happens and let the reader judge importance.
- Take a stance, disclose bias and doubt, then answer the strongest counterargument or concede it.
- Write like you speak: contractions, sentence-initial "but", first person. No performance: no pretend expertise, no pretend modesty, no forced roughness.
- Stop once the idea is fully said. The recap of things to avoid and the manufactured quotable ending are the two usual bad endings; return to a concrete point and stop.

## 5. Revise

- Flag every suspect passage; delete it if the piece survives. Keep a hedge only when the doubt is real; an uneasy hedge goes.
- Relation test: wedge "because", "although" or "so" between two adjacent short sentences. If you must invent the relation, there is none - merge the pair or add the real connector.
- The gate catches the `NOT_X_BUT_Y` family and the AI-word lists; you watch what it cannot match - the variant with no leading `it's`, triples, generic conclusions, staged significance.
- Revision is re-arranging, not polishing: move the third paragraph first, cut the part you are proudest of, find the real sentence buried in the written one. After the cuts, restore the life you trimmed by accident - the quip, the picture.
- Read it aloud. The ear catches what the eye skips: a paragraph that drags, a clause that runs out of breath, three sentences with one shape.

## 6. Agents and detectors

A model is good at the mechanical rewrite: less formal, deeper expert, simplified English. It cannot supply your experience, your measured numbers, what you got wrong, or the belief you defend in public. Use it for ideation, adversarial editing and technical review; keep the human material.

When an agent drafted the text, an AI-text detector is a guide, not the goal. Chase the causes it points at, never the score alone; a clean score with no perspective is still empty.

## 7. Gate

Run `make prose` (or `python scripts/check_prose.py --diff <base>`) before submitting, and `check_prose.py --before A --after B` after a rewrite: a rewrite keeps every number, identifier, URL and quote. Never weaken a rule to pass; fix the sentence.

## 8. Evidence

- verdict: no observed effect - not yet measured; the skill shipped with the memory records and the always-on trigger, so any effect is confounded until a controlled before/after set runs. Falsifier: D-20261210-CEO-5.
- baseline: check_prose STRONG families, NOT_X_BUT_Y and conclusion colon, plus the AGENTS.md writing standard at e84432b6.
- source: [Addy Osmani on X](https://x.com/addyosmani/status/2130198795678015606) - accessed 2026-12-10 (mechanism only; measured word-run overlap with the source is in the review record).

## 9. Guardrails

- Does not replace AGENTS.md, the prose gate or the red lines; if it conflicts, they win and this file is fixed.
- Never bypasses self-check, independent review, the PR or the Reviewer-only merge.
- Changing it is normal work: branch, commit in the fixed style, PR, review, merge. Never edit it on main.
