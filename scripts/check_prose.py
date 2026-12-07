#!/usr/bin/env python3
"""Fail a changed prose line on a high-precision AI tell, and a rewrite that drops a fact.

``--diff BASE`` reads ``git diff -U0 BASE...HEAD``, keeps added lines in Markdown
files, and reports a tell as ``path:line: <id> <what>``. Fenced code, inline code,
tables, YAML frontmatter, raw HTML, URLs and headings are skipped, so only prose
is judged. ``--before A --after B`` extracts numbers, backticked identifiers,
URLs and double-quoted strings from both files and fails when A has a token B
lost or changed.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

STRONG = (
    ("chatbot-residue", re.compile(r"\bas an ai\b", re.I), "chatbot residue 'as an AI'"),
    (
        "chatbot-residue",
        re.compile(r"\bi hope this helps\b", re.I),
        "chatbot residue 'I hope this helps'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\blet me know if you\b", re.I),
        "chatbot residue 'let me know if you'",
    ),
    ("staged-opener", re.compile(r"\bin today's\b", re.I), "staged opener 'in today's'"),
    (
        "staged-opener",
        re.compile(r"\bwhen it comes to\b", re.I),
        "staged opener 'when it comes to'",
    ),
    (
        "staged-opener",
        re.compile(r"\bit is important to note\b", re.I),
        "staged opener 'it is important to note'",
    ),
    ("staged-opener", re.compile(r"\bhere is what\b", re.I), "staged opener 'here is what'"),
    ("staged-opener", re.compile(r"\bhere is this\b", re.I), "staged opener 'here is this'"),
    ("staged-opener", re.compile(r"\blet's dive\b", re.I), "staged opener 'let's dive'"),
    ("ai-word", re.compile(r"\bdelve\b", re.I), "AI word 'delve'"),
    ("ai-word", re.compile(r"\btapestry\b", re.I), "AI word 'tapestry'"),
    ("ai-word", re.compile(r"\bpivotal\b", re.I), "AI word 'pivotal'"),
    ("ai-word", re.compile(r"\brobust\b", re.I), "AI word 'robust'"),
    ("ai-word", re.compile(r"\bseamless\b", re.I), "AI word 'seamless'"),
    ("ai-word", re.compile(r"\bleverage\b", re.I), "AI word 'leverage'"),
    ("ai-word", re.compile(r"\blandscape\b", re.I), "AI word 'landscape'"),
    (
        "inflated-significance",
        re.compile(r"\bstands? as a testament\b", re.I),
        "inflated significance 'stands as a testament'",
    ),
    (
        "inflated-significance",
        re.compile(r"\ba testament to\b", re.I),
        "inflated significance 'a testament to'",
    ),
    (
        "inflated-significance",
        re.compile(r"\bplays? a (?:pivotal|crucial|key|vital) role\b", re.I),
        "inflated significance 'plays a pivotal/crucial/key/vital role'",
    ),
    (
        "inflated-significance",
        re.compile(r"\bunderscores? the importance\b", re.I),
        "inflated significance 'underscores the importance'",
    ),
    (
        "inflated-significance",
        re.compile(r"\bmarking a (?:pivotal|crucial) moment\b", re.I),
        "inflated significance 'marking a pivotal/crucial moment'",
    ),
    (
        "inflated-significance",
        re.compile(r"\bsetting the stage for\b", re.I),
        "inflated significance 'setting the stage for'",
    ),
    (
        "inflated-significance",
        re.compile(r"\ba step in the right direction\b", re.I),
        "inflated significance 'a step in the right direction'",
    ),
    (
        "inflated-significance",
        re.compile(r"\bthe future looks bright\b", re.I),
        "inflated significance 'the future looks bright'",
    ),
    (
        "inflated-significance",
        re.compile(r"\bexciting times (?:ahead|lie ahead)\b", re.I),
        "inflated significance 'exciting times ahead/lie ahead'",
    ),
    (
        "shallow-ing",
        re.compile(
            r",\s+(?:highlighting|underscoring|emphasizing|showcasing|reflecting|"
            r"symbolizing|contributing to|fostering|cultivating|encompassing)\s+"
            r"(?:the|its|their)\s+"
            r"(?:importance|significance|value|role|legacy|commitment|impact|"
            r"dedication|beauty|diversity|range)\b",
            re.I,
        ),
        "shallow -ing tail '..., highlighting the value'",
    ),
    (
        "shallow-ing",
        re.compile(r",\s+showcasing how\b", re.I),
        "shallow -ing tail '..., showcasing how'",
    ),
    (
        "sales-language",
        re.compile(r"\bgame[- ]changers?\b", re.I),
        "sales language 'game-changer'",
    ),
    (
        "sales-language",
        re.compile(r"\bunlocks? the (?:power|potential)\b", re.I),
        "sales language 'unlock the power/potential'",
    ),
    (
        "sales-language",
        re.compile(r"\bcutting[- ]edge\b", re.I),
        "sales language 'cutting-edge'",
    ),
    (
        "sales-language",
        re.compile(r"\bworld[- ]class\b", re.I),
        "sales language 'world-class'",
    ),
    (
        "sales-language",
        re.compile(r"\bmust[- ]visit\b", re.I),
        "sales language 'must-visit'",
    ),
    (
        "sales-language",
        re.compile(r"\bbreathtaking\b", re.I),
        "sales language 'breathtaking'",
    ),
    (
        "sales-language",
        re.compile(r"\bnestled in the heart of\b", re.I),
        "sales language 'nestled in the heart of'",
    ),
    (
        "borrowed-authority",
        re.compile(
            r"\b(?:experts?|researchers?|stud(?:y|ies)|analysts?|observers?)\s+"
            r"(?:say|says|believe|believes|agree|argue|argues|show|shows|suggest|suggests)\b",
            re.I,
        ),
        "borrowed authority 'experts say'",
    ),
    (
        "knowledge-cutoff",
        re.compile(r"\bas of my (?:knowledge|training)\b", re.I),
        "knowledge cutoff 'as of my knowledge/training'",
    ),
    (
        "knowledge-cutoff",
        re.compile(r"\bup to my last training\b", re.I),
        "knowledge cutoff 'up to my last training'",
    ),
    (
        "knowledge-cutoff",
        re.compile(r"\bi do not have access to real-time\b", re.I),
        "knowledge cutoff 'I do not have access to real-time'",
    ),
    (
        "knowledge-cutoff",
        re.compile(r"\bbased on available information\b", re.I),
        "knowledge cutoff 'based on available information'",
    ),
    (
        "knowledge-cutoff",
        re.compile(r"\bit is believed that\b", re.I),
        "knowledge cutoff 'it is believed that'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\bgreat question\b", re.I),
        "chatbot residue 'great question'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\bcertainly!", re.I),
        "chatbot residue 'certainly!'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\bof course!", re.I),
        "chatbot residue 'of course!'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\bwould you like me to\b", re.I),
        "chatbot residue 'would you like me to'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\bshould i continue\b", re.I),
        "chatbot residue 'should I continue'",
    ),
    (
        "chatbot-residue",
        re.compile(r"\byou are absolutely right\b", re.I),
        "chatbot residue 'you are absolutely right'",
    ),
    ("ai-word", re.compile(r"\btestament\b", re.I), "AI word 'testament'"),
    (
        "ai-word",
        re.compile(r"\bshowcas(?:e|es|ed|ing)\b", re.I),
        "AI word 'showcase'",
    ),
    ("ai-word", re.compile(r"\bintricate\b", re.I), "AI word 'intricate'"),
    (
        "ai-word",
        re.compile(r"\bmeticulous(?:ly)?\b", re.I),
        "AI word 'meticulous(ly)'",
    ),
    ("ai-word", re.compile(r"\bvibrant\b", re.I), "AI word 'vibrant'"),
    (
        "ai-word",
        re.compile(r"\bever-evolving\b", re.I),
        "AI word 'ever-evolving'",
    ),
    (
        "ai-word",
        re.compile(r"\bin the realm of\b", re.I),
        "AI word 'in the realm of'",
    ),
    (
        "ai-word",
        re.compile(r"\bnavigate the complexities\b", re.I),
        "AI word 'navigate the complexities'",
    ),
    ("ai-word", re.compile(r"\bdeep dive\b", re.I), "AI word 'deep dive'"),
)

NOT_X_BUT_Y = (
    re.compile(r"\bnot\s+(?:just|only|merely)\b[^.!?\n]{0,160}\bbut\b", re.I),
    re.compile(r"\bit(?:'s| is)\s+not\b[^.!?\n]{0,160}[.!?]\s+(?:it(?:'s| is)|but)\b", re.I),
    re.compile(r"\bit(?:'s| is)\s+not\b[^.!?\n]{0,160}[,;]\s*it(?:'s| is)\b", re.I),
)

CONCLUSION_COLON = (re.compile(r"\bthe (?:core|point|reality|truth|key) (?:of it )?is\s*:", re.I),)

WEAK_OPENER = re.compile(
    r"(?:^|[.!?][\"')\]]*\s+)(?:moreover|furthermore|additionally)\b", re.I | re.M
)
SENTENCE = re.compile(r"[^.!?]+[.!?]?")
WORD = re.compile(r"[A-Za-z0-9][\w'’-]*")
LIST_LINE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
INLINE_CODE = re.compile(r"`[^`\n]+`")
URL = re.compile(r"https?://[^\s<>)\]]+")
LINK_TARGET = re.compile(r"\]\([^)]*\)")
HTML_TAG = re.compile(r"<[^>\n]+>")
HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
FENCE = re.compile(r"^\s*(`{3,}|~{3,})")

NUMBER = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)*(?:%|ms|min|[smhKkMBx])?(?![\w])")
QUOTE = re.compile(r'"([^"\n]{1,300})"')
CURLY_QUOTE = re.compile(r"“([^”\n]{1,300})”")
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def added_lines(base: str, repo: Path) -> dict[str, list[tuple[int, str]]]:
    done = git(repo, "diff", "--no-color", "--no-ext-diff", "-U0", f"{base}...HEAD")
    if done.returncode != 0:
        raise SystemExit(f"git diff {base}...HEAD failed: {done.stderr.strip()}")
    files: dict[str, list[tuple[int, str]]] = {}
    path = ""
    line_no = 0
    for line in done.stdout.splitlines():
        if line.startswith("+++ "):
            target = line[4:].strip()
            path = target[2:] if target.startswith("b/") else target
            continue
        match = HUNK.match(line)
        if match:
            line_no = int(match.group(1))
            continue
        if not path or not line.startswith("+") or line.startswith("+++"):
            continue
        if path.endswith(".md"):
            files.setdefault(path, []).append((line_no, line[1:]))
        line_no += 1
    return files


def file_text(path: str, repo: Path) -> str:
    done = git(repo, "show", f"HEAD:{path}")
    if done.returncode == 0:
        return done.stdout
    local = repo / path
    return local.read_text(encoding="utf-8", errors="replace") if local.exists() else ""


def fence_map(text: str) -> list[bool]:
    flags: list[bool] = []
    fence: tuple[str, int] | None = None
    for line in text.splitlines():
        stripped = line.lstrip()
        if fence is not None:
            flags.append(True)
            if stripped.startswith(fence[0] * fence[1]):
                fence = None
            continue
        match = FENCE.match(line)
        if match:
            fence = (match.group(1)[0], len(match.group(1)))
            flags.append(True)
            continue
        flags.append(False)
    return flags


def frontmatter_map(text: str) -> list[bool]:
    lines = text.splitlines()
    flags = [False] * len(lines)
    if not lines or lines[0].strip() != "---":
        return flags
    for index, line in enumerate(lines):
        flags[index] = True
        if index and line.strip() == "---":
            break
    return flags


def prose(text: str) -> str:
    text = INLINE_CODE.sub(" ", text)
    text = URL.sub(" ", text)
    text = LINK_TARGET.sub("] ", text)
    text = HTML_TAG.sub(" ", text)
    return text


def prose_parts(parts: list[str]) -> list[str]:
    """Clean a paragraph, treating a code span that wraps onto several lines.

    ``prose`` reads one line, so a span that opens on one line and closes on a
    later one keeps both backticks and a tell inside it fires. Pair the
    backticks on the joined paragraph instead. The mask replaces the span with
    the same number of spaces, and each line is sliced back at its own width,
    so ``locate`` still maps a match to the line it started on.
    """
    joined = " ".join(parts)
    masked = INLINE_CODE.sub(lambda match: " " * len(match.group(0)), joined)
    cleaned = []
    start = 0
    for part in parts:
        cleaned.append(prose(masked[start : start + len(part)]))
        start += len(part) + 1
    return cleaned


def skipped(raw: str, fenced: bool, in_frontmatter: bool) -> bool:
    if fenced or in_frontmatter or "|" in raw or HEADING.match(raw):
        return True
    stripped = raw.strip()
    return not stripped or stripped.startswith("<")


def words(text: str) -> int:
    return len(WORD.findall(text))


def sentence_lengths(text: str) -> list[int]:
    return [words(part) for part in SENTENCE.findall(text) if part.strip()]


def punchy(text: str) -> bool:
    lengths = sentence_lengths(text)
    if len(lengths) < 4:
        return False
    last = lengths[-1]
    prior = lengths[-4:-1]
    return 3 <= last <= 6 and min(prior) >= 8 and max(prior) - min(prior) <= 3


def locate(parts: list[str], offset: int) -> int:
    cursor = 0
    for index, part in enumerate(parts):
        end = cursor + len(part)
        if offset <= end:
            return index
        cursor = end + 1
    return max(len(parts) - 1, 0)


def paragraph_findings(
    path: str,
    lines: list[tuple[int, str]],
    parts: list[str],
    has_list: bool,
) -> list[str]:
    parts = prose_parts(parts)
    text = " ".join(parts)
    found: list[str] = []
    for tell_id, pattern, what in STRONG:
        for match in pattern.finditer(text):
            found.append(f"{path}:{lines[locate(parts, match.start())][0]}: {tell_id} {what}")
    for pattern in NOT_X_BUT_Y:
        for match in pattern.finditer(text):
            found.append(
                f"{path}:{lines[locate(parts, match.start())][0]}: not-x-but-y 'not X but Y'"
            )
    for pattern in CONCLUSION_COLON:
        for match in pattern.finditer(text):
            found.append(
                f"{path}:{lines[locate(parts, match.start())][0]}: conclusion-colon 'the ... is:'"
            )
    dashes = text.count("—")
    total = words(text)
    if dashes and dashes * 200 > total:
        found.append(
            f"{path}:{lines[0][0]}: em-dash-density {dashes} em dash(es) in {total} word(s)"
        )
    weak = len(WEAK_OPENER.findall(text))
    if not has_list and punchy(text):
        weak += 1
    if weak >= 2:
        found.append(
            f"{path}:{lines[0][0]}: weak-tell-corroboration {weak} weak tell(s) in one paragraph"
        )
    return found


def check_diff(base: str) -> int:
    repo = Path.cwd()
    files = added_lines(base, repo)
    findings: list[str] = []
    checked = 0
    for path, added in files.items():
        text = file_text(path, repo)
        fenced = fence_map(text)
        front = frontmatter_map(text)
        paragraph: list[tuple[int, str]] = []
        parts: list[str] = []
        has_list = False

        def flush(target: str = path) -> None:
            nonlocal paragraph, parts, has_list
            if parts:
                findings.extend(paragraph_findings(target, paragraph, parts, has_list))
            paragraph = []
            parts = []
            has_list = False

        expected = 0
        for line_no, raw in added:
            if expected and line_no != expected:
                flush()
            expected = line_no + 1
            index = line_no - 1
            inside_fence = fenced[index] if 0 <= index < len(fenced) else False
            inside_front = front[index] if 0 <= index < len(front) else False
            if skipped(raw, inside_fence, inside_front):
                flush()
                continue
            checked += 1
            paragraph.append((line_no, raw))
            parts.append(raw)
            has_list = has_list or bool(LIST_LINE.match(raw))
        flush()
    for finding in findings:
        print(finding)
    print(
        f"# prose: {len(findings)} finding(s) in {checked} added prose line(s) since {base}",
        file=sys.stderr,
    )
    return 1 if findings else 0


def tokens(text: str) -> dict[str, set[str]]:
    return {
        "number": set(NUMBER.findall(text)),
        "identifier": set(INLINE_CODE.findall(text)),
        "url": {match.rstrip(".,;:") for match in URL.findall(text)},
        "quote": set(QUOTE.findall(text)) | set(CURLY_QUOTE.findall(text)),
    }


def check_preservation(before: Path, after: Path) -> int:
    old = tokens(before.read_text(encoding="utf-8", errors="replace"))
    new = tokens(after.read_text(encoding="utf-8", errors="replace"))
    missing = [
        f"missing {kind}: {token}"
        for kind in ("number", "identifier", "url", "quote")
        for token in sorted(old[kind] - new[kind])
    ]
    for line in missing:
        print(line)
    print(
        f"# preservation: {len(missing)} token(s) lost between {before} and {after}",
        file=sys.stderr,
    )
    return 1 if missing else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--diff", metavar="BASE", help="check added Markdown lines since BASE")
    parser.add_argument("--before", metavar="PATH", help="prose before a rewrite")
    parser.add_argument("--after", metavar="PATH", help="prose after a rewrite")
    args = parser.parse_args(argv)
    if args.diff:
        if args.before or args.after:
            parser.error("--diff cannot be combined with --before/--after")
        return check_diff(args.diff)
    if args.before or args.after:
        if not (args.before and args.after):
            parser.error("--before and --after are required together")
        return check_preservation(Path(args.before), Path(args.after))
    parser.error("choose --diff BASE or --before A --after B")
    return 2


if __name__ == "__main__":
    sys.exit(main())
