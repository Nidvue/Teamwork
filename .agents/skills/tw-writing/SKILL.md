---
name: tw-writing
description: "Use when writing any prose deliverable - an article, README, guide, doc, report, release note, PR body or long answer: pick one reader, close their context gap, make one arguable claim, cut fluff, and revise by reorganising. Pairs with the prose gate, never replaces it."
kind: workflow
---

# tw-writing - one reader, one claim, revise by reorganising

Owner: CEO
Related: [AGENTS.md](../../../AGENTS.md), [prose gate](../../../scripts/check_prose.py)

## 1. What it is

Five passes over one claim, for one reader. The prose gate catches the surface tells; this skill covers the decisions before and after the gate.

| Pass | Question | Done when |
|---|---|---|
| Reader | Who exactly is this for, and what do they bring? | one named reader; their correct, stale and missing context written down |
| Claim | What one sentence should they leave with, and can it be argued with? | one arguable claim, stated near the start |
| Draft | Does each paragraph answer the last or set up the next? | first sentence earns the second; headings are not carrying the structure |
| Revise | What must survive, what can go, what must come back? | structure fixed before sentences; preservation list checked; relation test clean |
| Read | Where does that reader lose the thread? | attention drops marked and fixed; read-aloud clean |

## 2. Reader

Choose one reader you can see in your head: a job, a stage of life, a need. A piece for everyone softens every choice and helps no one at either extreme.

List what they bring: what is correct, what is stale, what is a misconception. What they bring and what they need are two different lists, and the gap between them is the piece. The common first-draft failure is jumping from the question you want to answer straight to the answer, skipping what the reader already knows.

When the author gives you a sample of their writing, read it before planning: sentence length, word choice, punctuation, how they open, how they move between ideas. The sample outranks every rule below - borrow the habits, never its experiences, numbers or opinions. With no sample, match the genre: a blog keeps humour and first person, a reference page stays neutral.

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

Fix structure before sentences, and facts before style. Work down this list:

1. **Preserve first.** When rules collide, rank them: information and certainty, then the user's scope and register, then the author's voice, then expression fixes. A pattern hit never outranks a fact.
2. **Outline test.** Read the first sentence of every paragraph in sequence. If they form a clean summary, the text is an outline with paragraphs attached - rewrite the structure, not the wording.
3. **Paragraph audit.** Each paragraph answers one question the previous one raised. The sequence "what happened, why, result, meaning" is a machine order; break it with a real counterexample, an objection that stands, or a reversal of your own earlier point.
4. **Middle third.** Put something the opening did not predict there, and change the texture between neighbouring paragraphs.
5. **Sentences.** Clear the gate's families (`NOT_X_BUT_Y`, including the variant with no leading `it's`, and the AI-word lists), then the tells it cannot match: staging, rhythm by rule, inflation, formatting, chat residue, wrong reader.
6. **Relation test.** Wedge "because", "although" or "so" between two adjacent short sentences. If you must invent the relation, there is none - merge the pair or add the real connector.
7. **Register.** Drop web-speak and lecture tone, then put the author's edge back. After the cuts, restore the life you trimmed by accident - the quip, the picture.

The preservation list: numbers, names, dates, quotes, citations, rankings, negation, the thing compared, scope, condition, time, completion, attribution. "May" stays "may", a plan stays a plan, correlation does not become cause. When a detail is missing, ask for it or write a plainer sentence - never invent one to look concrete. Keep a hedge only when the doubt is real; an uneasy hedge goes.

A lone pattern hit is not an edit reason. Quotations, titles, proper names, a device used on purpose and an informal register stay. When nothing is wrong, return the text unchanged; that is a result, not a failure to work.

Editing someone else's draft: report before you rewrite. Name each finding with its located passage, the proposed edit, and why the rest is left alone; the draft is not rewritten before the author replies. Then apply the smallest accepted change, re-run the gate, and show the before and after.

## 6. Read

Re-read as the named reader, not as the author. Mark where attention drops, where a term arrives before the reader needs it, where the decision arrives last. Fix the paragraph around the main point instead of patching the flagged phrase. Then read it aloud: the ear catches a dragging paragraph, a clause out of breath, three sentences with one shape.

## 7. Agents and detectors

A model is good at the mechanical rewrite: less formal, deeper expert, simplified English. It cannot supply your experience, your measured numbers, what you got wrong, or the belief you defend in public. Use it for ideation, adversarial editing and technical review; keep the human material.

When an agent drafted the text, an AI-text detector is a guide, not the goal. Chase the causes it points at, never the score alone; a clean score with no perspective is still empty. A detector score is not a target, and expanding the text to lower it changes what the text says. Read a sample of a detector's hits before trusting its frequency: a regex matches surface form, not meaning.

## 8. Gate

Run `make prose` (or `python scripts/check_prose.py --diff <base>`) before submitting, and `check_prose.py --before A --after B` after a rewrite: a rewrite keeps every number, identifier, URL and quote. Never weaken a rule to pass; fix the sentence.

## 9. Evidence

- verdict: no observed effect - not yet measured; the skill shipped with the memory records and the always-on trigger, so any effect is confounded until a controlled before/after set runs. Falsifiers: D-20261210-CEO-5, D-20261211-CEO, D-20261212-CEO.
- measurement design for the controlled set: matched pairs - same topic and facts, aligned length, one source per pair, results kept separate per source; a corpus-level finding is not a significance test on one draft.
- baseline: check_prose STRONG families, NOT_X_BUT_Y and conclusion colon, plus the AGENTS.md writing standard at e84432b6.
- source: [Addy Osmani on X](https://x.com/addyosmani/status/2130198795678015606) - accessed 2026-12-10 (mechanism only; measured word-run overlap with the source is in the review record).
- source: de-AI-flavor writing set pinned 2026-12-11 - humanizer@a32f2440 (MIT), Humanizer-zh@f4518a8e (MIT), stop-slop@8da1f030 (MIT), shuorenhua@dede75a3 (MIT), nuwa-skill@f6bd92f9 (MIT), De-AI-Prompt-Enhancer@59eafed6 (no licence, public docs only) - mechanism study only, no copied expression.
- source: [Lieflat Less AI Tone](https://github.com/larashero3-dotcom/lieflat-less-ai-tone)@fe77df00 - accessed 2026-12-12 (CC BY-NC 4.0, mechanism only).

## 10. Guardrails

- Does not replace AGENTS.md, the prose gate or the red lines; if it conflicts, they win and this file is fixed.
- Never bypasses self-check, independent review, the PR or the Reviewer-only merge.
- Changing it is normal work: branch, commit in the fixed style, PR, review, merge. Never edit it on main.
