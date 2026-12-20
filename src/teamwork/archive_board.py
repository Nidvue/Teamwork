"""Archive entries, board merge renders, governance views, skills/lessons helpers, and code scanning."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
from fnmatch import fnmatch
from pathlib import Path

from . import board as boardlib
from . import config as _config
from . import records_shard
from .commit_identity import build_commit_message
from .config import (
    DEFAULT_BASE,
    DIR_DOCS,
    DIR_LOCKS,
    DIR_RUNTIME,
    KNOWLEDGE_KINDS,
    MAX_ROUNDS,
    SCAN_ROUTE,
)
from .gitutil import branch_worktree, git_timeout, is_git_repo
from .io import die, lock, write_lf
from .layout import (
    docs_dir,
    lessons_path,
    list_roles,
    roles_dir,
    work_docs_dir,
    work_repo,
)
from .names import clip, git_identity_args, one_line, personal_name_match
from .privacy import mask_personal_names
from .records import LESSON_FIELDS, find_knowledge, find_lesson, parse_lessons, today_iso


def _eng():
    from . import engine

    return engine


__all__ = [
    "ARCHIVE_CLIP_FIELDS",
    "ARCHIVE_HEADER",
    "ARCHIVE_VIEW_ENTRIES",
    "KNOWLEDGE_LOCK",
    "LESSONS_LOCK",
    "OFFLINE_SCAN",
    "OFF_VALUES",
    "SKILLS_LOCK",
    "UNREADABLE_SCAN",
    "VIEW_CLIP_LIMIT",
    "_board_stale_warning",
    "_board_tables",
    "_decision_ids_in",
    "_heading_clip",
    "_is_offline",
    "_knowledge_chain_end",
    "_knowledge_kind",
    "_print_dispute",
    "_scan_alerts",
    "_scan_remote",
    "all_branch_decision_ids",
    "archive_append",
    "archive_ensure_entry",
    "archive_path",
    "archive_set_merge_sha",
    "archive_view_text",
    "archive_write_repo",
    "commit_archive_merge_sha",
    "commit_records_entry",
    "find_lesson_anywhere",
    "kind_is_governance",
    "knowledge_lock_path",
    "lessons_lock_path",
    "next_lesson_id",
    "print_lesson",
    "render_board_at_merge",
    "role_lessons",
    "scan_owner",
    "skill_body",
    "skills_lock_path",
    "view_text",
]


def kind_is_governance(kind: str) -> bool:
    return kind in ("governance", "redline", "tribunal")


def _decision_ids_in(text: str) -> list:
    return re.findall(r"^##\s+(D-\d{8}-[A-Za-z0-9-]+)", text, re.MULTILINE)


def all_branch_decision_ids(root: Path) -> set:
    """Every decision id reachable from a branch tip, so ids are unique team-wide.

    A decision id is a project-wide identifier quoted by the archive and the ledger;
    allocating it from the current checkout alone lets two lanes on two branches
    write the same number and cite each other's record.
    """
    project = work_repo(root)
    if not is_git_repo(project):
        return set()
    names = (
        _eng().run_git(project, "for-each-ref", "--format=%(refname:short)", "refs/heads").stdout
    )
    seen: set = set()
    for branch in (n.strip() for n in names.splitlines() if n.strip()):
        show = _eng().run_git(project, "show", f"{branch}:docs/Team/Decisions.md")
        if show.returncode == 0:
            seen.update(_decision_ids_in(show.stdout))
        tree = _eng().run_git(project, "ls-tree", "--name-only", branch, "docs/Team/Decisions")
        if tree.returncode == 0:
            for rel in (
                ln.strip() for ln in tree.stdout.splitlines() if ln.strip().endswith(".md")
            ):
                shard = _eng().run_git(project, "show", f"{branch}:{rel}")
                if shard.returncode == 0:
                    seen.update(_decision_ids_in(shard.stdout))
    return seen


def _heading_clip(text: str, limit: int) -> str:
    """A heading taken from the decision's own words, cut at a word boundary.

    The finding (T-0031) was a committed entry rendering as "... section 2 (c": a
    hard slice at 60 characters cut mid-word. A clip on whitespace keeps the
    heading readable and never adds characters the author did not write.
    """
    clean = one_line(text)
    if len(clean) <= limit:
        return clean
    cut = clean[:limit].rsplit(" ", 1)[0].rstrip(" ,;:-")
    return (cut or clean[:limit]).rstrip() + "..."


VIEW_CLIP_LIMIT = 600

ARCHIVE_VIEW_ENTRIES = 8

ARCHIVE_CLIP_FIELDS = (
    "- self-check: ",
    "- author evidence: ",
    "- reviewer evidence: ",
    "- findings history: ",
)


def view_text(value, full: bool) -> str:
    """Render one free-text evidence field for a machine view.

    Clipped to ``VIEW_CLIP_LIMIT`` characters unless the caller passed ``--full``;
    the stored record always holds the whole value, so nothing is lost - the
    clipped view only defers the detail to ``--full``.
    """
    text = str(value or "")
    return text if full else clip(text, VIEW_CLIP_LIMIT)


def archive_view_text(text: str, full: bool) -> str:
    """Clip the evidence-bearing lines of an archive listing, keep the rest."""
    if full:
        return text
    lines = []
    for line in text.split("\n"):
        for field in ARCHIVE_CLIP_FIELDS:
            if line.startswith(field):
                lines.append(field + clip(line[len(field) :], VIEW_CLIP_LIMIT))
                break
        else:
            lines.append(line)
    return "\n".join(lines)


def skill_body(
    name: str,
    owner_role: str,
    description: str,
    body: str,
    by: str,
    kind: str = "workflow",
    lesson: str = "",
    context: str = "",
) -> str:
    """A skill file that is safe to share: it cannot replace the team rules."""
    frontmatter = [
        f"name: {name}",
        f"description: {json.dumps(one_line(description), ensure_ascii=False)}",
        f"kind: {kind}",
    ]
    if kind == "mistake" and lesson:
        frontmatter.append(f"prevents: {lesson}")
    prevents = ""
    if kind == "mistake":
        quote = context.strip() or (
            "> <quote the mistake, its cause and the rule that replaces it>"
        )
        prevents = (
            "## Prevents\n\n"
            f"{lesson or '<lesson id>'}: the recorded mistake this workflow stops recurring.\n\n"
            f"{quote}\n\n"
        )
    front = "\n".join(frontmatter)
    return f"""---
{front}
---

# {name}

Owner role: **{owner_role}** (created by {by} on {today_iso()}).

Use this skill when: {description.strip()}

## Why this exists

This flow is repetitive, widely reused and must stay consistent across every
{owner_role} instance. Extracted once so it is executed the same way every time.

{prevents}## Steps

{body.strip() or "1. <fill in the steps this skill standardises>"}

## Evidence

Every run records command + revision + observed result, as the team requires.

## Guardrails

- This skill does not replace `AGENTS.md`, the red lines, or the quality gates.
  If it conflicts with them, they win and this file must be fixed.
- It never bypasses: self-check, independent review, the PR, or the Reviewer-only
  merge. It may not weaken or skip a test layer.
- Changing this skill is normal work: branch, commit with the fixed message style,
  PR, review, merge. Never edit it on `main`.
"""


LESSONS_LOCK = "lessons.lock"
SKILLS_LOCK = "skills.lock"
KNOWLEDGE_LOCK = "knowledge.lock"


def lessons_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / LESSONS_LOCK


def skills_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / SKILLS_LOCK


def knowledge_lock_path(root: Path) -> Path:
    return root / DIR_RUNTIME / DIR_LOCKS / KNOWLEDGE_LOCK


def role_lessons(root: Path) -> list:
    """Every role's lesson records as ``(role, item, path)``, role order stable."""
    found = []
    for role in list_roles(root):
        path = lessons_path(root, role)
        for item in parse_lessons(path):
            found.append((role, item, path))
    return found


def find_lesson_anywhere(root: Path, handle: str):
    """Locate one globally unique lesson id across every role's Lessons.md."""
    for role, item, path in role_lessons(root):
        if item["id"].upper() == (handle or "").strip().upper():
            items = parse_lessons(path)
            index = find_lesson(items, handle)
            if index is not None:
                return role, index, items[index], path
    return None


def next_lesson_id(root: Path) -> str:
    """``L-`` plus four digits, allocated from every role's Lessons.md."""
    highest = 0
    for _role, item, _path in role_lessons(root):
        match = re.fullmatch(r"L-(\d{4,})", item["id"])
        if match:
            highest = max(highest, int(match.group(1)))
    return f"L-{highest + 1:04d}"


def print_lesson(item: dict) -> None:
    print(f"# {item['id']} - {item['mistake']}")
    for field in LESSON_FIELDS:
        print(f"- {field}: {item.get(field, '')}")


def _knowledge_kind(value: str, default: str = "") -> str:
    """The five kinds, or `default` when the flag was not given (16.5)."""
    raw = (value or default or "").strip().lower()
    if not raw:
        return default
    if raw not in KNOWLEDGE_KINDS:
        die(
            f"unknown knowledge kind '{value}'; choose one of {', '.join(KNOWLEDGE_KINDS)}",
            2,
        )
    return raw


def _knowledge_chain_end(items: list, start: str) -> str:
    """The id at the end of a superseded record's forward chain.

    A record carries at most one ``superseded_by`` edge and that edge always names
    a record created later (15.2), so walking it terminates; the guard is for a
    hand-edited file, which the command never writes.
    """
    index = find_knowledge(items, start)
    seen = set()
    while index is not None:
        current = items[index]
        if current["status"] != "superseded":
            break
        nxt = (current.get("superseded_by") or "").strip()
        if not nxt or nxt in seen:
            break
        seen.add(nxt)
        index = find_knowledge(items, nxt)
    if index is None:
        return start
    return items[index]["id"]


ARCHIVE_HEADER = (
    "# ARCHIVE - accepted results\n\n"
    "Owner: CEO. Appended automatically when a task passes independent review. The\n"
    "team's evidence ledger: what shipped, by whom, verified how, at which revision.\n"
    "Gate order: owner self-check -> Reviewer verdict -> entry below.\n"
)


def archive_path(root: Path) -> Path:
    return docs_dir(root) / "Archive.md"


def archive_write_repo(root: Path, t: dict) -> Path:
    """The work tree the archive entry for ``t`` must be written in.

    An archive entry is project output, so it belongs on the base branch: that is
    the branch whose history records what shipped, and it is the branch the merge
    advances. Writing it wherever the command happened to run puts it on a lane
    branch (where it is lost when the branch is retired) or leaves it uncommitted
    in an unrelated checkout, and after the merge the base has no entry at all.
    So the entry is written in the work tree that holds the task's base branch,
    falling back to the project root when no work tree has it checked out (then
    ``pr merge`` re-creates the entry on the base before it commits the records).
    """
    project = _eng().project_of(root)
    base = (t.get("base") or "").strip() or DEFAULT_BASE
    wt = branch_worktree(project, base) if is_git_repo(project) else None
    return wt if wt is not None else project


def _archive_files(docs_path: Path) -> list[Path]:
    return list(records_shard.record_paths(docs_path, "Archive.md"))


def _archive_has_entry(docs_path: Path, task_id: str, branch: str) -> bool:
    heading_re = re.compile(rf"^##\s+{re.escape(task_id)}(?:\s|$)", re.M)
    prefix = "- branch / merge: "
    for candidate in _archive_files(docs_path):
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if not branch and heading_re.search(text):
            return True
        if branch:
            for line in text.split("\n"):
                if not line.startswith(prefix):
                    continue
                entry_branch, _, _merge = line[len(prefix) :].rstrip().rpartition(" / ")
                if entry_branch == branch:
                    return True
    return False


def _archive_append_unlocked(
    root: Path, owner: str, t: dict, base_repo: Path, *, dedup_branchless: bool = False
) -> tuple[str, bool]:
    docs_path = base_repo.joinpath(*DIR_DOCS)
    path = docs_path / "Archive.md"
    branch = (t.get("branch") or "").strip()
    if dedup_branchless and not branch and _archive_has_entry(docs_path, t["id"], ""):
        try:
            return str(path.relative_to(_eng().project_of(root))), False
        except ValueError:  # pragma: no cover
            return str(path), False
    title = mask_personal_names(_eng().mask_secret_shapes(t["title"]))
    quoted = {
        "title": title,
        "self-check": _eng()._quoted(t, "self_note"),
        "author evidence": _eng()._quoted(t, "evidence"),
        "reviewer evidence": _eng()._quoted(t, "review_evidence"),
        "findings history": _eng()._quoted(t, "findings"),
        "owner": owner,
        "claimed by": t.get("claimed_by") or owner,
        "reviewer": t.get("reviewer") or "reviewer",
        "task / issue": t.get("shared") or "-",
        "area": t.get("area") or "-",
        "branch": branch or "-",
    }
    for label, value in quoted.items():
        if personal_name_match(value):
            die(
                f"refusing to record {t['id']} (review failure): its {label} field "
                "still names a person after masking; fix the task record - nothing "
                "was written or committed"
            )
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        f"## {t['id']} · {quoted['title']}  ({owner})",
        f"- date: {today_iso()}",
        f"- priority: {t['priority']}",
        f"- owner: {owner} role (work by: {quoted['claimed by']})",
        f"- reviewer: {quoted['reviewer']}",
        f"- task / issue: {quoted['task / issue']}",
        f"- area: {quoted['area']}",
        f"- self-check: {quoted['self-check']}",
        f"- author evidence: {quoted['author evidence']}",
        f"- reviewer evidence: {quoted['reviewer evidence']}",
        f"- findings history: {quoted['findings history']}",
        f"- branch / merge: {quoted['branch']} / pending",
        "",
    ]
    if not path.exists():
        write_lf(path, ARCHIVE_HEADER + "\n")
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        if not path.read_text(encoding="utf-8").endswith("\n\n"):
            fh.write("\n")
        fh.write("\n".join(lines))
    try:
        return str(path.relative_to(_eng().project_of(root))), True
    except ValueError:  # pragma: no cover
        return str(path), True


def archive_ensure_entry(root: Path, owner: str, t: dict, repo: Path | None = None) -> str:
    """Guarantee ``repo``'s archive names the task, appending if needed.

    The review pass writes the entry, but it writes it in whatever work tree it
    ran in - historically a lane branch. By merge time the base branch then has
    no entry for the branch at all, so the merge has nothing to repoint and the
    base keeps no record that the work shipped. ``pr merge`` calls this after it
    switches to the base: when the entry is already there nothing changes, and
    when it is missing the accepted-results entry is appended on the base and
    rides along in the same ``chore(records)`` commit as the other records.

    A task with no branch is deduplicated by its own heading (``## T-0001 ``)
    rather than by a ``- branch / merge:`` line, because its entry has no branch
    to match: it is written once and a second ensure is a no-op.
    """
    branch = (t.get("branch") or "").strip()
    base_repo = repo or _eng().project_of(root)
    docs_path = base_repo.joinpath(*DIR_DOCS)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "archive.lock"):
        if _archive_has_entry(docs_path, t["id"], branch):
            return f"# archive: {branch or t['id']} already has an entry on the base"
        if _eng().archive_append is archive_append:
            _archive_append_unlocked(root, owner, t, base_repo)
            return (
                f"# archive: wrote the accepted-results entry for {branch or t['id']} on the base"
            )
    _eng().archive_append(root, owner, t, repo=repo)
    return f"# archive: wrote the accepted-results entry for {branch or t['id']} on the base"


def commit_records_entry(root: Path, t: dict, by: str) -> str:
    """Commit a branchless pass's archive entry on the base branch.

    A task with no branch never reaches ``pr merge``: nothing integrates, so the
    entry the pass wrote stays uncommitted in whichever work tree held the base
    and the base archives nothing (L-0001: two accepted deliverables with no
    entry, restored by a reviewer's hand). The pass commits it itself, with the
    same ``chore(records)`` commit the merge writes, and only that one path.
    """
    repo = _eng().archive_write_repo(root, t)
    base = (t.get("base") or "").strip() or DEFAULT_BASE
    if _eng().current_branch(repo) != base:
        return (
            f"# archive: entry written, but {base} is not checked out here, so it "
            "stays uncommitted until a merge or a rebase lands it"
        )
    owned = _eng()._merge_owned_paths(repo, t["id"])
    dirty = [rel for rel in owned if rel in _eng()._uncommitted_paths(repo)]
    if not dirty:
        return "# archive: entry already committed on the base"
    producer, fallback_note = _eng()._producer_commit_identity(t)
    message = build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "records",
            "task": t["id"],
            "producers": t.get("claimed_by") or by,
            "goal": f"record the accepted result of {t['id']}",
            "deliverable": ", ".join(dirty),
            "why": "a branchless deliverable never merges, so its entry needs its own commit",
            "status": "recorded",
            "result": f"review {t.get('review_status')} by {by}" + fallback_note,
        },
    )
    _eng().run_git(repo, "add", "--", *dirty)
    committed = _eng().run_git(
        repo,
        *git_identity_args(producer, repo),
        *_eng()._sign_args(repo, root),
        "commit",
        "-q",
        "-F",
        "-",
        "--",
        *dirty,
        timeout=git_timeout(),
        env=_eng()._merge_commit_env(repo, producer),
        stdin_text=message,
    )
    if committed.returncode != 0:
        _eng().run_git(repo, "reset", "-q", "--", *dirty)
        die(
            "could not commit the accepted-results entry (a hook or config "
            "blocked it)" + _eng()._signing_hint(repo, root) + "; "
            "the entry stays in the work tree for a retry:\n  "
            + (committed.stderr.strip() or committed.stdout.strip() or "(no output)").replace(
                "\n", "\n  "
            )
        )
    return f"# archive: committed the accepted-results entry for {t['id']} on {base}"


def archive_append(root: Path, owner: str, t: dict, repo: Path | None = None) -> str:
    """Append an accepted-results entry for ``t`` and say where it was written.

    ``repo`` is the work tree to write in; it defaults to the work tree holding
    the task's base branch (see ``archive_write_repo``), so the entry lands on
    the branch the merge will advance and its records commit can pick it up.
    """
    base_repo = repo or _eng().archive_write_repo(root, t)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "archive.lock"):
        written, _created = _archive_append_unlocked(root, owner, t, base_repo)
    return written


def _find_archive_branch_matches(
    docs_path: Path, branch: str
) -> tuple[list[tuple[Path, int]], list[tuple[Path, int]], list[str]]:
    separator = " / "
    prefix = "- branch / merge: "
    pending = "pending"
    matched: list[tuple[Path, int]] = []
    pending_hits: list[tuple[Path, int]] = []
    recorded: list[str] = []
    for candidate in _archive_files(docs_path):
        try:
            lines = candidate.read_text(encoding="utf-8").split("\n")
        except OSError:
            continue
        for index, line in enumerate(lines):
            if not line.startswith(prefix):
                continue
            field = line[len(prefix) :].rstrip()
            entry_branch, _, entry_merge = field.rpartition(separator)
            if entry_branch != branch:
                continue
            matched.append((candidate, index))
            if entry_merge == pending:
                pending_hits.append((candidate, index))
            else:
                recorded.append(entry_merge)
    return matched, pending_hits, recorded


def archive_set_merge_sha(root: Path, branch: str, sha: str, repo: Path | None = None) -> str:
    """Point the archive entry of a merged branch at the real merge revision.

    ``archive_append`` runs when the review passes - before anyone has merged -
    so it can only write ``pending`` in the ``branch / merge`` field. Once
    ``pr merge`` has produced the revision, that one field is rewritten in
    place: the entry is located by the branch written in its own
    ``- branch / merge:`` line, no other line is touched, and a repeat call
    with the same sha changes nothing (a re-run of the close-out is safe).
    Returns the line the caller prints, including the no-match case.

    ``repo`` is the work tree that holds the archive file to edit. It defaults
    to the project root, but ``pr merge`` passes the work tree the merge landed
    in so the rewrite follows the base branch instead of whichever checkout
    happens to sit at the project root.

    Only the *pending* entry is repointed, and of several pending entries for
    the same branch only the last one: a task reworked after a merge reuses its
    branch name, so its second archive entry names the same branch as the first.
    Rewriting every match would overwrite the earlier merge revision with the
    newer one and destroy the record of the first merge.
    """
    docs_path = (repo or _eng().project_of(root)).joinpath(*DIR_DOCS)
    if not _archive_files(docs_path):
        return f"# archive: no archive file yet, so {branch} has no entry to update"
    separator = " / "
    prefix = "- branch / merge: "
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "archive.lock"):
        matched, pending_hits, recorded = _find_archive_branch_matches(docs_path, branch)
        if pending_hits:
            target_path, index = pending_hits[-1]
            lines = target_path.read_text(encoding="utf-8").split("\n")
            lines[index] = f"{prefix}{branch}{separator}{sha}"
            _eng().atomic_write(target_path, "\n".join(lines))
    if not matched:
        return (
            f"# archive: no entry names branch {branch}, so nothing points at {sha} "
            "(the entry is written by the review pass)"
        )
    if not pending_hits:
        if sha in recorded:
            return f"# archive: {branch} already records the merge at {sha} (no change)"
        return (
            f"# archive: {branch} has no entry awaiting its merge revision (already "
            f"recorded: {', '.join(recorded) or 'none'}), so nothing points at {sha}"
        )
    if len(pending_hits) > 1:
        return (
            f"# archive: entry for {branch} now records the merge at {sha} "
            f"({len(pending_hits)} entries awaited one; the latest was updated)"
        )
    return f"# archive: entry for {branch} now records the merge at {sha}"


def commit_archive_merge_sha(
    root: Path, here: Path, branch: str, sha: str, pr: dict, merger: str
) -> str:
    """Repoint the archive entry at the merge revision AND commit that rewrite.

    Rewriting the work tree alone leaves ``pending`` in the base branch's HEAD,
    makes the next merge in the same repository die on
    ``git checkout <base>`` ("local changes would be overwritten"), and lets a
    later, unrelated commit absorb the edit - an author's commit silently
    carrying a Reviewer record. So the rewrite is committed here, on the base
    branch the merge just landed on, with the Reviewer identity; the merge
    commit itself stays the revision the archive names.

    Returns the line(s) the caller prints. If the entry cannot be found or the
    commit is refused, the work tree is restored to the committed state so the
    repository is never left dirty by a merge.
    """
    base = pr.get("base") or DEFAULT_BASE
    docs_path = here.joinpath(*DIR_DOCS)
    message = _eng().archive_set_merge_sha(root, branch, sha, repo=here)
    archive_paths = _archive_files(docs_path)
    if not archive_paths:
        return message
    rels = [path.relative_to(here).as_posix() for path in archive_paths]
    dirty_raw = _eng().run_git(here, "status", "--porcelain", "--", *rels).stdout
    if not dirty_raw.strip():
        return message
    dirty_rels = [
        line[3:].strip() for line in dirty_raw.splitlines() if len(line) > 3 and line[3:].strip()
    ] or rels
    staged = _eng().run_git(here, "add", "--", *dirty_rels)
    if staged.returncode != 0:
        _eng().run_git(here, "checkout", "--", *dirty_rels)
        die(
            f"merged {pr['id']} at {sha}, but the archive rewrite could not be "
            f"staged (the entry still says 'pending'):\n  "
            f"{staged.stderr.strip() or staged.stdout.strip()}",
            2,
        )
    producer, fallback_note = _eng()._producer_commit_identity(None, pr)
    close_msg = build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "records",
            "task": pr.get("task"),
            "producers": pr.get("author"),
            "goal": f"the archive names the merge revision of {pr['id']}",
            "deliverable": f"record the merge revision of {pr['id']} in Archive.md",
            "docs": ", ".join(dirty_rels),
            "why": (
                "the archive entry is written at review time, before the merge "
                "exists, so it can only say 'pending'"
            ),
            "status": f"merged into {base}",
            "result": f"{branch} -> {sha}" + fallback_note,
        },
    )
    with tempfile.TemporaryDirectory() as message_dir:
        message_file = Path(message_dir) / "archive-commit-message.txt"
        message_file.write_text(close_msg, encoding="utf-8")
        committed = _eng().run_git(
            here,
            *git_identity_args(producer, here),
            *_eng()._sign_args(here, root),
            "commit",
            "-q",
            "-F",
            str(message_file),
            "--",
            *dirty_rels,
            timeout=git_timeout(),
            env=_eng()._merge_commit_env(here, producer),
        )
    if committed.returncode != 0:
        _eng().run_git(here, "reset", "-q", "--", *dirty_rels)
        _eng().run_git(here, "checkout", "--", *dirty_rels)
        die(
            f"merged {pr['id']} at {sha}, but the archive rewrite could not be "
            "committed (a hook or config blocked it). The merge stands and the "
            "archive entry still says 'pending':\n  "
            + (committed.stderr.strip() or committed.stdout.strip() or "(no output)").replace(
                "\n", "\n  "
            ),
            2,
        )
    close_sha = _eng().run_git(here, "rev-parse", "--short", "HEAD").stdout.strip()
    _eng().ledger_append(
        root,
        "pr.merge.archive",
        merger,
        pr.get("task") or "",
        f"{pr['id']}: Archive.md names {branch} -> {sha} (record commit {close_sha})",
        close_sha,
    )
    return f"{message}\n# committed the archive rewrite on {base} at {close_sha}"


def _board_tables(args, root: Path) -> int:
    """Render or check ``docs/Team/Board.md``'s task tables against the queues.

    ``--write`` replaces both tables in the work tree this lane is in and exits 0;
    ``--check`` leaves the file untouched and exits 1 naming every differing row.
    The committed board is the projection of the queues, so an unreadable or empty
    queue set is an error (2), never a clean check.
    """

    path = work_docs_dir(root) / "Board.md"
    if not path.is_file():
        die(f"no board at {path}: the committed projection is docs/Team/Board.md", 2)
    try:
        tasks = boardlib.queues(root)
    except ValueError as exc:
        die(f"cannot read the role queues under {roles_dir(root)}: {exc}", 2)
    if not tasks and not _eng()._queues_initialised(root):
        die(f"no task records under {roles_dir(root)}: run `teamwork.py init` first", 2)
    before = path.read_text(encoding="utf-8")
    missing = [anchor for anchor in _eng().BOARD_ANCHORS if anchor not in before]
    if missing:
        die(
            f"{path} is not a rendered board: missing "
            + ", ".join(repr(anchor) for anchor in missing)
            + "; the skeleton `init` copies is templates/Docs/Board.md",
            2,
        )
    try:
        after = boardlib.render(tasks, before, root)
        found = boardlib.problems(tasks, before, root)
    except ValueError as exc:
        die(f"cannot compare {path} with the queues: {exc}", 2)
    if getattr(args, "write", False):
        changed = after != before
        if changed:
            write_lf(path, after)
        dropped = sorted(set(boardlib.board_rows(before)) - set(boardlib.board_rows(after)))
        queues_read = len({key[0] for key in tasks})
        if getattr(args, "json", False):
            print(
                json.dumps(
                    {
                        "board": str(path),
                        "written": changed,
                        "tasks": len(tasks),
                        "queues": queues_read,
                        "dropped": [f"{role} {tid}" for role, tid in dropped],
                    }
                )
            )
        else:
            verb = "wrote" if changed else "unchanged"
            print(f"{verb} {path}: {len(tasks)} task(s) across {queues_read} queue(s)")
            for role, tid in dropped:
                print(f"note: {role} {tid} left the table - no in-scope queue record for it now")
        return 0

    if getattr(args, "json", False):
        print(json.dumps({"board": str(path), "ok": not found, "problems": found}))
    elif found:
        print(f"{path} does not match the role queues:")
        print("\n".join(found))
    else:
        print(f"{path} matches the role queues: {len(tasks)} task(s)")
    return 1 if found else 0


def _board_stale_warning(pr: dict, rel: str, why: str) -> str:
    """The loud report for a merge that landed but could not re-render the board.

    Failing the command here would un-record a merge that already happened, so the
    render is reported instead - but never silently: the base branch is left with a
    board that contradicts the queues, and nothing else re-renders it (D-0006: the
    engine has no post-merge render besides this one).
    """
    base = pr.get("base") or DEFAULT_BASE
    return (
        f"# WARNING: the merge of {pr.get('id')} is LANDED, but {rel} on {base} is STALE.\n"
        f"#   {why}\n"
        "#   the merge is recorded; repair the board on the base branch with:\n"
        f"#     teamwork.py board --write   # in the work tree that holds {base}\n"
        f"#     git commit -m 'chore(records): re-render {rel}' -- {rel}"
    )


def render_board_at_merge(root: Path, repo: Path, pr: dict) -> str:
    """Re-render ``docs/Team/Board.md`` from the queues on the base and commit it.

    The board is a projection of the role queues, so a copy riding a feature branch
    conflicts with the next board merge by construction (P-0057 vs P-0058 conflicted
    in three regions because each branch carried its own render). The merging
    Reviewer is the one writer: the task and PR records have just moved to
    ``done``/``merged``, so this render is the only one that can make the landed
    board equal the queues, and it runs after the merge commit and the records
    commit that precede it.

    Returns the lines to print. A missing board or one that carries no task tables
    is a note, not a failure: there is no table to be stale. A render that cannot be
    written or committed is reported loudly and never un-records the merge.
    """
    rel = "/".join(DIR_DOCS) + "/Board.md"
    path = repo.joinpath(*DIR_DOCS) / "Board.md"
    if not path.is_file():
        return f"# board: no {rel} in the work tree holding the base; nothing to render"
    try:
        before = path.read_text(encoding="utf-8")
    except OSError as exc:
        return _board_stale_warning(pr, rel, f"cannot read it: {exc}")
    missing = [anchor for anchor in _eng().BOARD_ANCHORS if anchor not in before]
    if missing:
        return (
            f"# board: {rel} carries no task tables (missing "
            + ", ".join(repr(anchor) for anchor in missing)
            + "); nothing to render"
        )
    try:
        tasks = boardlib.queues(root)
        if not tasks:
            raise ValueError(f"no task records under {roles_dir(root)}")
        after = boardlib.render(tasks, before, root)
    except (OSError, ValueError, StopIteration) as exc:
        return _board_stale_warning(pr, rel, f"cannot render it from the queues: {exc}")
    if after == before:
        return f"# board: {rel} already matches the queues at the merge"
    try:
        write_lf(path, after)
    except OSError as exc:
        return _board_stale_warning(pr, rel, f"cannot write it: {exc}")
    staged = _eng().run_git(repo, "add", "--", rel)
    if staged.returncode != 0:
        _eng().run_git(repo, "checkout", "--", rel)
        return _board_stale_warning(
            pr, rel, "cannot stage it: " + (staged.stderr.strip() or staged.stdout.strip())
        )
    producer, fallback_note = _eng()._producer_commit_identity(None, pr)
    message = build_commit_message(
        producer,
        {
            "type": "chore",
            "area": "records",
            "task": pr.get("task"),
            "producers": pr.get("author"),
            "goal": f"the landed board equals the queues after {pr.get('id')}",
            "deliverable": f"re-render {rel} at the merge",
            "why": (
                "the board is a projection of the queues, so the merging Reviewer "
                "writes it once the landing has moved them"
            ),
            "status": f"landed on {pr.get('base') or DEFAULT_BASE}",
            "result": f"{pr.get('id')} merged; board rendered from the live queues" + fallback_note,
        },
    )
    committed = _eng().run_git(
        repo,
        *git_identity_args(producer, repo),
        *_eng()._sign_args(repo, root),
        "commit",
        "-q",
        "-F",
        "-",
        "--",
        rel,
        timeout=git_timeout(),
        env=_eng()._merge_commit_env(repo, producer),
        stdin_text=message,
    )
    if committed.returncode != 0:
        _eng().run_git(repo, "reset", "-q", "--", rel)
        _eng().run_git(repo, "checkout", "--", rel)
        return _board_stale_warning(
            pr,
            rel,
            "cannot commit it (a hook or config blocked it): "
            + (committed.stderr.strip() or committed.stdout.strip() or "(no output)"),
        )
    sha = _eng().run_git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    return f"# board: rendered {rel} from the queues at the merge ({sha})"


UNREADABLE_SCAN = "unreadable: "
OFFLINE_SCAN = "offline: "
OFF_VALUES = ("0", "off", "no", "false")


def _is_offline() -> bool:
    """`TEAMWORK_OFFLINE=1` (or true/yes/on) means offline, as the name says."""
    raw = (os.environ.get("TEAMWORK_OFFLINE") or "").strip().lower()
    return raw not in ("", "auto", *OFF_VALUES)


def _scan_remote(project: Path) -> tuple[str, str]:
    """``(owner, repo)`` from ``origin``, or ``("", "")`` when it is not a forge."""
    proc = _eng().run_git(project, "remote", "get-url", "origin")
    if proc.returncode != 0:
        return "", ""
    url = proc.stdout.strip()
    match = re.search(r"[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?$", url)
    if not match:
        return "", ""
    return match.group(1), match.group(2)


def scan_owner(path: str, project: Path | None = None) -> str:
    """The role that owns ``path``, from the file-ownership map ``SCAN_ROUTE``.

    ``lstrip("./")`` would be a character-set strip and turn ``.github/x.yml``
    into ``github/x.yml``, silently killing the ``.github/**`` route; strip only a
    leading ``./`` and a leading ``/``.
    """
    rel = path.replace("\\", "/")
    while rel.startswith("./"):
        rel = rel[2:]
    rel = rel.lstrip("/")
    route = SCAN_ROUTE
    if project is not None:
        if (Path(project) / _config.F_REPO_CONFIG).is_file():
            route = _config.scan_route_for(project)
    for pattern, role in route:
        if fnmatch(rel, pattern):
            return role
    return _eng().SCAN_OWNER_ROLE


def _scan_alerts(project: Path, limit: int, full: bool) -> tuple[list, str]:
    """Read the host's open code-scanning alerts.

    Returns the alerts and a one-line provenance string naming the command that
    produced them, so the report can carry an evidence line instead of a claim.
    A host without a scanner is not an error: it returns ``([], "<why>")`` and the
    caller prints the degraded mode rather than pretending there are zero alerts.
    ``TEAMWORK_OFFLINE`` set to an off value skips the API call entirely with an
    explicit offline provenance, never a false "zero alerts" claim.
    """
    if _is_offline():
        return [], OFFLINE_SCAN + "skipped - TEAMWORK_OFFLINE is set, no gh api call"
    owner, repo = _eng()._scan_remote(project)
    if not owner:
        return [], UNREADABLE_SCAN + "no origin remote here"
    other_forge = _eng()._forge_is_non_github(project)
    if other_forge:
        return [], f"{UNREADABLE_SCAN}code scanning is not readable on {other_forge}"
    cmd = [
        "gh",
        "api",
        f"repos/{owner}/{repo}/code-scanning/alerts?state=open&per_page={limit}",
        "--jq",
        "[.[] | {number, rule: .rule.id, severity: .rule.severity,"
        " description: .rule.description, path: .most_recent_instance.location.path,"
        " line: .most_recent_instance.location.start_line,"
        " ref: .most_recent_instance.ref, state}]",
    ]
    try:
        done = subprocess.run(
            cmd,
            cwd=str(project),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return [], f"{UNREADABLE_SCAN}could not run gh: {exc}"
    if done.returncode != 0:
        reason = (done.stderr or done.stdout).strip().splitlines()
        detail = reason[-1] if reason else f"gh exited {done.returncode}"
        return [], f"{UNREADABLE_SCAN}code scanning is not readable for {owner}/{repo}: {detail}"
    try:
        alerts = json.loads(done.stdout or "[]")
    except ValueError:
        return [], f"{UNREADABLE_SCAN}gh returned output that is not JSON"
    return alerts, f"gh api repos/{owner}/{repo}/code-scanning/alerts?state=open -> {len(alerts)}"


def _print_dispute(d: dict) -> None:
    print(
        f"- {d['id']} [{d['status']}] round={d['round']}/{MAX_ROUNDS} "
        f"escalated={'yes' if d['escalated'] else 'no'}"
    )
    print(f"    topic:  {d['topic']}")
    print(
        f"    raised: {d['raised_by']} -> {d['against']}"
        + (f"  task={d['task']}" if d["task"] else "")
    )
    if d["position"]:
        print(f"    claim:  {d['position']}")
    if d["evidence"]:
        print(f"    evidence: {d['evidence']}")
    for r in d["rounds"]:
        print(f"    r{r['n']} {r['by']} ({r['date']}): {r['text']}")
    if d["signed"] or d["decision"]:
        print(f"    ruling: signed=[{', '.join(d['signed'])}] {d['decision']}")
