---
name: tw-think-first
description: "before starting any coding task: turn the instruction into stated assumptions, the simplest scope, a surgical diff plan and verifiable success criteria"
kind: workflow
---

# tw-think-first

Owner role: **ceo** (created by TechnicalWriter on 2026-12-22).

Use this skill when: before starting any coding task: turn the instruction into stated assumptions, the simplest scope, a surgical diff plan and verifiable success criteria

## Why this exists

This flow is repetitive, widely reused and must stay consistent across every
ceo instance. Extracted once so it is executed the same way every time.

## Steps

# Think-first: four gates before code

Owner: CEO
Related: [AGENTS.md](../../../AGENTS.md) | [tw-decision-first](../tw-decision-first/SKILL.md) | [tw-brief-intake](../tw-brief-intake/SKILL.md)

## What it is

Four gates between an instruction and a diff. Each gate leaves a record a
Reviewer can check. Skipping one is how a lane builds the wrong thing quickly.

| # | Gate | Do | Leave in the record |
|---|---|---|---|
| 1 | Think first | Restate the goal; list every assumption; ask only what blocks you | `assumed:` lines in the task note, or a `Q-` question |
| 2 | Simplest solution | Pick the least change that meets the criteria; name what you rejected | one line: chosen scope, rejected alternatives |
| 3 | Surgical change | Map every file and line you touch to a requirement; drop the rest | `task set --files` with the exact paths |
| 4 | Goal-driven | Rewrite the vague instruction as verifiable success statements before the first line | criteria records or acceptance lines in the task body |

In practice gate 4 runs before gate 2: you cannot pick the simplest solution
without knowing what success means. The working order is 1 -> 4 -> 2 -> 3.

## How to run it

1. **Read the task and its inputs**, not the neighbours. Quote the instruction
   back with its ambiguities marked.
2. **Write the assumptions.** `assumed: <statement>; if wrong: <what changes>`.
   An assumption that would change the design is a blocking question, not a
   guess: record it with `teamwork ask add`, leave the task `blocked`, stop.
3. **Write the success criteria** as statements you can run or read: a command
   and its expected output, a file and its required content, a count.
4. **Pick the smallest solution.** Prefer an existing file over a new one, a
   check over a mechanism, a record over code. Reject an abstraction until a
   second use exists.
5. **Plan the diff.** For each planned change name the criterion it serves. A
   change with no criterion is out of scope: file it as a task instead.
6. **Re-read your own diff before self-check** against the plan: every changed
   line maps back, and nothing else changed.

## Evidence

- gate 1: `assumed: ...` lines in the note, or an answered `Q-` record
- gate 2: `chose <x> over <y> because <criterion>` - one line
- gate 3: `task set ... --files` lists only owned paths; `preflight` reports no
  slice warning
- gate 4: each criterion names its verification command and the observed result
- verdict: no observed effect - adopted 2026-12-22 with no control run, so the
  skill claims nothing yet; a later measure replaces this row

## Pitfalls

- Guessing an interface instead of asking: one wrong assumption costs a whole
  review round.
- Gold-plating: an abstraction, a config knob or a new file nobody asked for is
  scope, not quality.
- Drive-by edits: fixing a nearby typo mixes concerns and hides the real diff.
- Criteria written after the code: they describe what was built, not what was
  needed.
- Asking the user what the repository already answers: research first, then one
  consolidated question.

## Guardrails

This skill never replaces `AGENTS.md`, the red lines or the quality gates. On a
fully specified task the gates take minutes; on a vague one they are the task.

## Evidence

Every run records command + revision + observed result, as the team requires.

## Guardrails

- This skill does not replace `AGENTS.md`, the red lines, or the quality gates.
  If it conflicts with them, they win and this file must be fixed.
- It never bypasses: self-check, independent review, the PR, or the Reviewer-only
  merge. It may not weaken or skip a test layer.
- Changing this skill is normal work: branch, commit with the fixed message style,
  PR, review, merge. Never edit it on `main`.
