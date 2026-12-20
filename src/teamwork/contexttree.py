"""Read-only ``ctx://`` context tree indexing, level rendering, and scope scoring."""

from __future__ import annotations

import re
from pathlib import Path

from .config import (
    CONTEXT_CHILD_CAP,
    CONTEXT_FIND_LIMIT,
    CONTEXT_HEADING_CAP,
    CONTEXT_MEMORY_LAYERS,
    CONTEXT_NAMESPACES,
    CONTEXT_NODE_TYPES,
    CONTEXT_ROOT,
    F_GLOBAL,
    F_TASKS,
)
from .harness import parse_frontmatter
from .io import die
from .layout import (
    context_doc_files,
    context_docs_dir,
    context_skill_files,
    global_dir,
    knowledge_path,
    lessons_path,
    list_roles,
    memory_layer_path,
    role_dir,
)
from .names import one_line
from .records import (
    KNOWLEDGE_FIELDS,
    KNOWLEDGE_OPTIONAL,
    LESSON_FIELDS,
    knowledge_tags,
    normalise_tags,
    parse_knowledge,
    parse_lessons,
    parse_memory,
    parse_tasks,
)

__all__ = [
    "CONTEXT_CHILD_CAP",
    "CONTEXT_FIND_LIMIT",
    "CONTEXT_HEADING_CAP",
    "CONTEXT_MEMORY_LAYERS",
    "CONTEXT_NAMESPACES",
    "CONTEXT_NODE_TYPES",
    "CONTEXT_ROOT",
    "ContextNode",
    "FENCE_RE",
    "_CONTEXT_TASK_FIELDS",
    "_HEADING_RE",
    "_context_count",
    "_context_dir",
    "_context_doc_l0",
    "_context_heading_lines",
    "_context_headings",
    "_context_in_scope",
    "_context_knowledge_fields",
    "_context_l0",
    "_context_l1_lines",
    "_context_l2_lines",
    "_context_lesson_fields",
    "_context_memory_fields",
    "_context_plural",
    "_context_quote",
    "_context_record_node",
    "_context_require",
    "_context_score",
    "_context_skill_description",
    "_context_task_fields",
    "_context_unsafe",
    "context_tree",
    "strip_fences",
]

FENCE_RE = re.compile(r"^\s*(```|~~~).*?^\s*\1.*?$", re.S | re.M)
_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")

_CONTEXT_TASK_FIELDS = (
    "priority",
    "status",
    "deps",
    "feature",
    "shared",
    "tags",
    "mandate",
    "mandate_basis",
    "intake_key",
    "area",
    "kind",
    "repro",
    "repro_artifacts",
    "repro_by",
    "review",
    "review_status",
    "review_profile",
    "self_check",
    "self_note",
    "self_artifacts",
    "reviewer",
    "review_claim",
    "review_claim_ts",
    "review_claim_profile",
    "review_claim_lease",
    "review_evidence",
    "review_artifacts",
    "claimed_by",
    "branch",
    "base",
    "worktree",
    "pr",
    "merge_commit",
    "review_fails",
    "review_fail_rev",
    "review_mechanical",
    "review_detects",
    "forced",
    "evidence",
    "findings",
    "created",
    "updated",
)


def strip_fences(text: str) -> str:
    """Drop fenced blocks, keeping their line count and the text around them."""
    return FENCE_RE.sub(lambda m: "\n" * m.group(0).count("\n"), text)


class ContextNode:
    """One address in the ctx:// tree.

    ``children is None`` is a leaf (record, doc, skill); a list is a directory.
    ``record`` carries the parsed markdown record for knowledge, lessons, memory
    and tasks, so the levels are rendered from the same parser the CLI uses.
    """

    __slots__ = ("uri", "type", "name", "path", "record", "tags", "children", "count_label")

    def __init__(
        self,
        uri: str,
        node_type: str,
        name: str,
        *,
        path: Path | None = None,
        record: dict | None = None,
        tags=None,
        children: list | None = None,
        count_label: str = "children",
    ) -> None:
        self.uri = uri
        self.type = node_type
        self.name = name
        self.path = path
        self.record = record
        self.tags = list(tags or [])
        self.children = children
        self.count_label = count_label


def _context_plural(count: int, singular: str, plural: str = "") -> str:
    if count == 1:
        return singular
    return plural or singular + "s"


def _context_count(node: ContextNode) -> str:
    count = len(node.children or [])
    if node.count_label == "children":
        word = _context_plural(count, "child", "children")
    elif node.count_label == "entries":
        word = _context_plural(count, "entry", "entries")
    else:
        word = _context_plural(count, node.count_label[:-1], node.count_label)
    return f"{count} {word}"


def _context_dir(uri: str, name: str, children: list, count_label: str = "children") -> ContextNode:
    return ContextNode(uri, "dir", name, children=list(children), count_label=count_label)


def _context_headings(text: str) -> list:
    out = []
    for raw in strip_fences(text).splitlines():
        match = _HEADING_RE.match(raw)
        if not match:
            continue
        title = re.sub(r"\s+#+\s*$", "", match.group(2)).strip()
        out.append((len(match.group(1)), title))
    return out


def _context_heading_lines(text: str) -> list:
    headings = _context_headings(text)[:CONTEXT_HEADING_CAP]
    if not headings:
        return []
    base = headings[0][0]
    return [f"{'  ' * max(0, level - base)}- {title}" for level, title in headings]


def _context_doc_l0(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    lines = strip_fences(text).splitlines()
    title = ""
    start = 0
    for index, raw in enumerate(lines):
        match = _HEADING_RE.match(raw)
        if match and len(match.group(1)) == 1:
            title = re.sub(r"\s+#+\s*$", "", match.group(2)).strip()
            start = index + 1
            break
    parts: list = []
    for raw in lines[start:]:
        line = raw.strip()
        if not line:
            if parts:
                break
            continue
        if _HEADING_RE.match(line):
            if parts:
                break
            continue
        parts.append(line)
    paragraph = one_line(" ".join(parts))
    if title and paragraph:
        return f"{title}: {paragraph}"
    return title or paragraph


def _context_skill_description(path: Path) -> str:
    try:
        fields = parse_frontmatter(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return ""
    return one_line(fields.get("description", ""))


def _context_l0(node: ContextNode) -> str:
    if node.children is not None:
        return _context_count(node)
    record = node.record or {}
    if node.type == "knowledge":
        return (
            f"[{record.get('kind') or 'fact'}] "
            f"{one_line(record.get('topic'))}: {one_line(record.get('statement'))}"
        )
    if node.type == "lesson":
        return f"[{record.get('status') or 'open'}] {one_line(record.get('mistake'))}"
    if node.type == "memory":
        return one_line(record.get("body"))
    if node.type == "task":
        return one_line(record.get("title"))
    if node.type == "doc":
        return _context_doc_l0(node.path) if node.path else ""
    if node.type == "skill":
        return _context_skill_description(node.path) if node.path else ""
    return ""


def _context_knowledge_fields(record: dict) -> list:
    lines = []
    for field in KNOWLEDGE_FIELDS:
        if field == "tags":
            value = knowledge_tags(record)
        elif field in ("importance", "uses"):
            value = str(int(record.get(field, 0)))
        else:
            value = one_line(record.get(field, ""))
        if not value and field in KNOWLEDGE_OPTIONAL:
            value = "-"
        lines.append(f"- {field}: {value}")
    return lines


def _context_lesson_fields(record: dict) -> list:
    lines = []
    for field in LESSON_FIELDS:
        if field in ("task", "skill") and not record.get(field):
            continue
        lines.append(f"- {field}: {one_line(record.get(field, ''))}")
    return lines


def _context_memory_fields(record: dict) -> list:
    return [
        f"- key: {one_line(record.get('key', ''))}",
        f"- importance: {int(record.get('importance', 0))}",
        f"- uses: {int(record.get('uses', 0))}",
        f"- created: {one_line(record.get('created', ''))}",
        f"- last_used: {one_line(record.get('last_used', ''))}",
        f"- tags: {one_line(record.get('tags', ''))}",
        f"- pinned: {'yes' if record.get('pinned') else 'no'}",
        f"- by: {one_line(record.get('by', ''))}",
        f"- src: {one_line(record.get('src', ''))}",
        f"- rev: {one_line(record.get('rev', ''))}",
    ]


_CONTEXT_CLIP_FIELDS = ("evidence", "self_note", "review_evidence", "findings")
_CONTEXT_L1_CLIP = 160


def _context_task_fields(record: dict) -> list:
    lines = [f"- title: {one_line(record.get('title', ''))}"]
    for field in _CONTEXT_TASK_FIELDS:
        value = record.get(field, "")
        if field == "review_fails":
            value = str(int(value or 0))
        else:
            text = one_line(value)
            if field in _CONTEXT_CLIP_FIELDS and len(text) > _CONTEXT_L1_CLIP:
                text = text[: _CONTEXT_L1_CLIP - 3] + "..."
            value = text
        lines.append(f"- {field}: {one_line(value)}")
    return lines


def _context_l1_lines(node: ContextNode) -> list:
    if node.children is not None:
        lines = [f"# {_context_count(node)}"]
        shown = node.children[:CONTEXT_CHILD_CAP]
        lines.extend(f"- {child.name} {_context_l0(child)}" for child in shown)
        if len(node.children) > CONTEXT_CHILD_CAP:
            lines.append(f"... {len(node.children) - CONTEXT_CHILD_CAP} more")
        return lines
    record = node.record or {}
    if node.type == "knowledge":
        return _context_knowledge_fields(record)
    if node.type == "lesson":
        return _context_lesson_fields(record)
    if node.type == "memory":
        return _context_memory_fields(record)
    if node.type == "task":
        return _context_task_fields(record)
    if node.type in ("doc", "skill") and node.path:
        try:
            return _context_heading_lines(node.path.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            return []
    return []


def _context_l2_lines(node: ContextNode) -> list:
    if node.children is not None:
        die(f"{node.uri} is a directory; L2 is a record or a file", 2)
    record = node.record or {}
    if node.type == "knowledge":
        return [f"## {record.get('id')} - {one_line(record.get('topic'))}"] + (
            _context_knowledge_fields(record)
        )
    if node.type == "lesson":
        return [f"## {record.get('id')} - {one_line(record.get('mistake'))}"] + (
            _context_lesson_fields(record)
        )
    if node.type == "memory":
        lines = [
            f"## {record.get('id')} · {one_line(record.get('key')) or 'note'}",
            *_context_memory_fields(record),
            "",
        ]
        body = str(record.get("body") or "").strip()
        if body:
            lines.append(body)
        return lines
    if node.type == "task":
        lines = [f"## {record.get('id')} · {one_line(record.get('title')) or 'task'}"]
        for field in _CONTEXT_TASK_FIELDS:
            value = record.get(field, "")
            if field == "review_fails":
                value = str(int(value or 0))
            lines.append(f"- {field}: {one_line(value)}")
        body = str(record.get("body") or "").strip()
        if body:
            lines.extend(["", body])
        return lines
    if node.type in ("doc", "skill") and node.path:
        try:
            return node.path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
    return []


def _context_record_node(
    uri: str, node_type: str, record: dict, path: Path, tags=None
) -> ContextNode:
    return ContextNode(uri, node_type, record.get("id", ""), path=path, record=record, tags=tags)


def context_tree(root: Path) -> tuple:
    """Build the whole view from the files on disk; return (root node, by-uri map)."""
    nodes: dict = {}

    def remember(node: ContextNode) -> ContextNode:
        nodes[node.uri] = node
        return node

    knowledge = parse_knowledge(knowledge_path(root))
    knowledge_children = [
        remember(
            _context_record_node(
                f"ctx://project/knowledge/{item['id']}",
                "knowledge",
                item,
                knowledge_path(root),
                tags=item["tags"],
            )
        )
        for item in knowledge
    ]
    skills = []
    for path in context_skill_files(root):
        name = path.parent.name
        skills.append(
            remember(ContextNode(f"ctx://project/skills/{name}", "skill", name, path=path))
        )
    docs_base = context_docs_dir(root)
    docs = []
    for path in context_doc_files(root):
        rel = path.relative_to(docs_base).as_posix()
        docs.append(remember(ContextNode(f"ctx://project/docs/{rel}", "doc", rel, path=path)))

    project = remember(
        _context_dir(
            "ctx://project",
            "project",
            [
                remember(
                    _context_dir(
                        "ctx://project/knowledge",
                        "knowledge",
                        knowledge_children,
                        "records",
                    )
                ),
                remember(_context_dir("ctx://project/skills", "skills", skills, "skills")),
                remember(_context_dir("ctx://project/docs", "docs", docs, "docs")),
            ],
        )
    )

    role_children = []
    for role in list_roles(root):
        base = f"ctx://role/{role}"
        lessons = [
            remember(
                _context_record_node(
                    f"{base}/lessons/{item['id']}",
                    "lesson",
                    item,
                    lessons_path(root, role),
                )
            )
            for item in sorted(
                parse_lessons(lessons_path(root, role)),
                key=lambda i: (
                    i["id"].split("-", 1)[0],
                    int(i["id"].split("-", 1)[1])
                    if "-" in i["id"] and i["id"].split("-", 1)[1].isdigit()
                    else 0,
                    i["id"],
                ),
            )
        ]
        tasks = [
            remember(
                _context_record_node(
                    f"{base}/tasks/{item['id']}",
                    "task",
                    item,
                    role_dir(root, role) / F_TASKS,
                    tags=normalise_tags(item.get("tags")),
                )
            )
            for item in sorted(
                parse_tasks(role_dir(root, role) / F_TASKS),
                key=lambda i: (
                    i["id"].split("-", 1)[0],
                    int(i["id"].split("-", 1)[1])
                    if "-" in i["id"] and i["id"].split("-", 1)[1].isdigit()
                    else 0,
                    i["id"],
                ),
            )
        ]
        memory_stores = []
        for layer in CONTEXT_MEMORY_LAYERS:
            path = memory_layer_path(root, role, layer)
            entries = [
                remember(
                    _context_record_node(
                        f"{base}/memory/{layer}/{item['id']}",
                        "memory",
                        item,
                        path,
                        tags=normalise_tags(item.get("tags")),
                    )
                )
                for item in parse_memory(path)
            ]
            memory_stores.append(
                remember(
                    ContextNode(
                        f"{base}/memory/{layer}",
                        "memory",
                        layer,
                        path=path,
                        children=entries,
                        count_label="entries",
                    )
                )
            )
        role_children.append(
            remember(
                _context_dir(
                    base,
                    role,
                    [
                        remember(_context_dir(f"{base}/lessons", "lessons", lessons, "lessons")),
                        remember(_context_dir(f"{base}/tasks", "tasks", tasks, "tasks")),
                        remember(_context_dir(f"{base}/memory", "memory", memory_stores, "stores")),
                    ],
                )
            )
        )

    global_path = global_dir(root) / F_GLOBAL
    global_entries = [
        remember(
            _context_record_node(
                f"ctx://global/memory/{item['id']}",
                "memory",
                item,
                global_path,
                tags=normalise_tags(item.get("tags")),
            )
        )
        for item in parse_memory(global_path)
    ]
    global_node = remember(
        _context_dir(
            "ctx://global",
            "global",
            [
                remember(
                    ContextNode(
                        "ctx://global/memory",
                        "memory",
                        "memory",
                        path=global_path,
                        children=global_entries,
                        count_label="entries",
                    )
                )
            ],
        )
    )
    role_node = remember(_context_dir("ctx://role", "role", role_children, "roles"))
    root_node = remember(
        _context_dir(
            "ctx://",
            "ctx://",
            [project, role_node, global_node],
            "namespaces",
        )
    )
    return root_node, nodes


def _context_unsafe(uri: str) -> bool:
    """A segment that could escape the view is unknown, never resolved."""
    if not isinstance(uri, str) or not uri.startswith(CONTEXT_ROOT):
        return True
    if "\\" in uri:
        return True
    rest = uri[len(CONTEXT_ROOT) :]
    if not rest:
        return False
    if rest.startswith("/"):
        return True
    for segment in rest.split("/"):
        if segment in ("", ".", ".."):
            return True
        if re.match(r"^[A-Za-z]:", segment):
            return True
    return False


def _context_require(nodes: dict, uri: str) -> ContextNode:
    if _context_unsafe(uri):
        die(f"unknown context URI '{uri}'", 2)
    node = nodes.get(uri)
    if node is None:
        die(f"unknown context URI '{uri}'", 2)
    return node


def resolve_context_node(root: Path, uri: str) -> ContextNode | None:
    """Resolve one context URI lazily without parsing unrelated namespaces."""
    if _context_unsafe(uri):
        return None
    target = uri.rstrip("/") if uri != CONTEXT_ROOT else CONTEXT_ROOT
    if target == CONTEXT_ROOT:
        return _context_dir(
            CONTEXT_ROOT,
            CONTEXT_ROOT,
            [
                _context_dir(
                    "ctx://project",
                    "project",
                    [
                        _context_dir("ctx://project/knowledge", "knowledge", [], "records"),
                        _context_dir("ctx://project/skills", "skills", [], "skills"),
                        _context_dir("ctx://project/docs", "docs", [], "docs"),
                    ],
                ),
                _context_dir(
                    "ctx://role",
                    "role",
                    [_context_dir(f"ctx://role/{r}", r, [], "children") for r in list_roles(root)],
                    "roles",
                ),
                _context_dir(
                    "ctx://global",
                    "global",
                    [
                        ContextNode(
                            "ctx://global/memory",
                            "memory",
                            "memory",
                            path=global_dir(root) / F_GLOBAL,
                            children=[],
                            count_label="entries",
                        )
                    ],
                ),
            ],
            "namespaces",
        )
    rest = target[len(CONTEXT_ROOT) :]
    parts = rest.split("/")
    ns = parts[0]
    if ns == "project":
        if len(parts) == 1:
            return _context_dir(
                "ctx://project",
                "project",
                [
                    _context_dir("ctx://project/knowledge", "knowledge", [], "records"),
                    _context_dir("ctx://project/skills", "skills", [], "skills"),
                    _context_dir("ctx://project/docs", "docs", [], "docs"),
                ],
            )
        sub = parts[1]
        if sub == "knowledge":
            kpath = knowledge_path(root)
            items = parse_knowledge(kpath)
            if len(parts) == 2:
                children = [
                    _context_record_node(
                        f"ctx://project/knowledge/{item['id']}",
                        "knowledge",
                        item,
                        kpath,
                        tags=item["tags"],
                    )
                    for item in items
                ]
                return _context_dir("ctx://project/knowledge", "knowledge", children, "records")
            if len(parts) == 3:
                want = parts[2]
                for item in items:
                    if item["id"] == want:
                        return _context_record_node(
                            target, "knowledge", item, kpath, tags=item["tags"]
                        )
            return None
        if sub == "skills":
            if len(parts) == 2:
                children = [
                    ContextNode(
                        f"ctx://project/skills/{path.parent.name}",
                        "skill",
                        path.parent.name,
                        path=path,
                    )
                    for path in context_skill_files(root)
                ]
                return _context_dir("ctx://project/skills", "skills", children, "skills")
            if len(parts) == 3:
                want = parts[2]
                for path in context_skill_files(root):
                    if path.parent.name == want:
                        return ContextNode(target, "skill", want, path=path)
            return None
        if sub == "docs":
            docs_base = context_docs_dir(root)
            if len(parts) == 2:
                children = [
                    ContextNode(
                        f"ctx://project/docs/{path.relative_to(docs_base).as_posix()}",
                        "doc",
                        path.relative_to(docs_base).as_posix(),
                        path=path,
                    )
                    for path in context_doc_files(root)
                ]
                return _context_dir("ctx://project/docs", "docs", children, "docs")
            rel = "/".join(parts[2:])
            candidate = (docs_base / rel).resolve()
            try:
                candidate.relative_to(docs_base.resolve())
            except ValueError:
                return None
            if candidate.is_file():
                return ContextNode(target, "doc", rel, path=candidate)
            return None
        return None
    if ns == "global":
        gpath = global_dir(root) / F_GLOBAL
        if len(parts) == 1:
            return _context_dir(
                "ctx://global",
                "global",
                [
                    ContextNode(
                        "ctx://global/memory",
                        "memory",
                        "memory",
                        path=gpath,
                        children=[],
                        count_label="entries",
                    )
                ],
            )
        if parts[1] == "memory":
            entries = parse_memory(gpath)
            if len(parts) == 2:
                children = [
                    _context_record_node(
                        f"ctx://global/memory/{item['id']}",
                        "memory",
                        item,
                        gpath,
                        tags=normalise_tags(item.get("tags")),
                    )
                    for item in entries
                ]
                return ContextNode(
                    "ctx://global/memory",
                    "memory",
                    "memory",
                    path=gpath,
                    children=children,
                    count_label="entries",
                )
            if len(parts) == 3:
                want = parts[2]
                for item in entries:
                    if item["id"] == want:
                        return _context_record_node(
                            target,
                            "memory",
                            item,
                            gpath,
                            tags=normalise_tags(item.get("tags")),
                        )
        return None
    if ns == "role":
        roles = list_roles(root)
        if len(parts) == 1:
            children = [_context_dir(f"ctx://role/{role}", role, [], "stores") for role in roles]
            return _context_dir("ctx://role", "role", children, "roles")
        role = parts[1]
        if role not in roles:
            return None
        base = f"ctx://role/{role}"
        if len(parts) == 2:
            return _context_dir(
                base,
                role,
                [
                    _context_dir(f"{base}/lessons", "lessons", [], "lessons"),
                    _context_dir(f"{base}/tasks", "tasks", [], "tasks"),
                    _context_dir(f"{base}/memory", "memory", [], "stores"),
                ],
            )
        sub = parts[2]
        if sub == "lessons":
            lpath = lessons_path(root, role)
            items = parse_lessons(lpath)
            if len(parts) == 3:
                children = [
                    _context_record_node(f"{base}/lessons/{item['id']}", "lesson", item, lpath)
                    for item in items
                ]
                return _context_dir(f"{base}/lessons", "lessons", children, "lessons")
            if len(parts) == 4:
                want = parts[3]
                for item in items:
                    if item["id"] == want:
                        return _context_record_node(target, "lesson", item, lpath)
            return None
        if sub == "tasks":
            tpath = role_dir(root, role) / F_TASKS
            items = parse_tasks(tpath)
            if len(parts) == 3:
                children = [
                    _context_record_node(
                        f"{base}/tasks/{item['id']}",
                        "task",
                        item,
                        tpath,
                        tags=normalise_tags(item.get("tags")),
                    )
                    for item in items
                ]
                return _context_dir(f"{base}/tasks", "tasks", children, "tasks")
            if len(parts) == 4:
                want = parts[3]
                for item in items:
                    if item["id"] == want:
                        return _context_record_node(
                            target,
                            "task",
                            item,
                            tpath,
                            tags=normalise_tags(item.get("tags")),
                        )
            return None
        if sub == "memory":
            if len(parts) == 3:
                children = [
                    ContextNode(
                        f"{base}/memory/{layer}",
                        "memory",
                        layer,
                        path=memory_layer_path(root, role, layer),
                        children=[],
                        count_label="entries",
                    )
                    for layer in CONTEXT_MEMORY_LAYERS
                ]
                return _context_dir(f"{base}/memory", "memory", children, "stores")
            layer = parts[3]
            if layer not in CONTEXT_MEMORY_LAYERS:
                return None
            mpath = memory_layer_path(root, role, layer)
            entries = parse_memory(mpath)
            if len(parts) == 4:
                children = [
                    _context_record_node(
                        f"{base}/memory/{layer}/{item['id']}",
                        "memory",
                        item,
                        mpath,
                        tags=normalise_tags(item.get("tags")),
                    )
                    for item in entries
                ]
                return ContextNode(
                    f"{base}/memory/{layer}",
                    "memory",
                    layer,
                    path=mpath,
                    children=children,
                    count_label="entries",
                )
            if len(parts) == 5:
                want = parts[4]
                for item in entries:
                    if item["id"] == want:
                        return _context_record_node(
                            target,
                            "memory",
                            item,
                            mpath,
                            tags=normalise_tags(item.get("tags")),
                        )
            return None
    return None


def _context_in_scope(uri: str, scope: str) -> bool:
    if scope == CONTEXT_ROOT:
        return True
    return uri == scope or uri.startswith(scope + "/")


def _context_score(node: ContextNode, tokens: list, normalised: str, l0: str, l1: str) -> int:
    l0f = l0.casefold()
    l1f = l1.casefold()
    score = 0
    if normalised and normalised in l0f:
        score += 5
    if tokens and all(token in l0f for token in tokens):
        score += 3
    score += 2 * sum(l0f.count(token) for token in tokens)
    score += sum(l1f.count(token) for token in tokens)
    if any(tag.casefold() in tokens for tag in node.tags):
        score += 1
    return score


def _context_quote(value) -> str:
    return "'" + one_line(value).replace("'", '"') + "'"
