"""Disposable SQLite FTS5 index over the ctx:// corpus.

The Markdown and JSONL records stay the Source of Truth. This module only
materialises a searchable copy under ``<Team>/Runtime/search.sqlite``; deleting
that file and rebuilding restores the same answers from the records.
"""

from __future__ import annotations

import datetime
import os
import sqlite3
import tempfile
from pathlib import Path

from .config import CONTEXT_ROOT, DIR_LOCKS, DIR_RUNTIME
from .io import _replace_with_retry, lock
from .ledger import ledger_head_path

INDEX_NAME = "search.sqlite"
TABLE = "documents"
SCHEMA = (
    "CREATE VIRTUAL TABLE documents USING fts5("
    "uri UNINDEXED, type UNINDEXED, l0 UNINDEXED, l1 UNINDEXED, "
    "tags UNINDEXED, content, tokenize='trigram')"
)
INSERT = "INSERT INTO documents (uri, type, l0, l1, tags, content) VALUES (?, ?, ?, ?, ?, ?)"
TRIGRAM_MIN = 3


class FTS5Unavailable(RuntimeError):
    """The running interpreter cannot create an FTS5 trigram virtual table."""


class IndexMissing(RuntimeError):
    """No index has been built in this team tree yet."""


def index_path(root: Path) -> Path:
    return root / DIR_RUNTIME / INDEX_NAME


def _fts5_error(exc: sqlite3.Error) -> FTS5Unavailable:
    message = (
        f"SQLite FTS5 is unavailable in this interpreter ({exc}); "
        "a trigram tokenizer is required for substring queries; "
        "the file-scan `teamwork context find` still works"
    )
    return FTS5Unavailable(message)


def require_fts5() -> None:
    connection = None
    try:
        connection = sqlite3.connect(":memory:")
        connection.execute(SCHEMA)
    except sqlite3.Error as exc:
        raise _fts5_error(exc) from exc
    finally:
        if connection is not None:
            connection.close()


def _read_only_uri(path: Path) -> str:
    return path.resolve().as_uri() + "?mode=ro"


def _source_stamp(root: Path, nodes: dict | None = None) -> tuple[str, str]:
    """Return ``(max_mtime_ns, ledger_head)`` across indexed corpus sources."""
    if nodes is None:
        from . import engine

        _tree, nodes = engine.context_tree(root)
    max_mtime = 0
    seen_paths: set[Path] = set()
    for node in nodes.values():
        path = node.path
        if path is None or path in seen_paths:
            continue
        seen_paths.add(path)
        try:
            mtime = path.stat().st_mtime_ns
        except OSError:
            continue
        if mtime > max_mtime:
            max_mtime = mtime
    head = ""
    head_file = ledger_head_path(root)
    try:
        if head_file.is_file():
            head = head_file.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        head = ""
    return str(max_mtime), head


def _documents(root: Path) -> tuple[list[dict], str, str]:
    from . import engine

    _tree, nodes = engine.context_tree(root)
    max_mtime, head = _source_stamp(root, nodes)
    documents = []
    for node in nodes.values():
        l0 = engine._context_l0(node)
        l1 = "\n".join(engine._context_l1_lines(node))
        tags = list(node.tags)
        content = " ".join(part for part in (l0, l1, " ".join(tags)) if part)
        if node.type in ("doc", "skill") and node.path is not None:
            try:
                text = node.path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
            content = " ".join(part for part in (content, text) if part)
        documents.append(
            {
                "uri": node.uri,
                "type": node.type,
                "l0": l0,
                "l1": l1,
                "tags": "\n".join(tags),
                "content": content,
            }
        )
    return sorted(documents, key=lambda item: item["uri"]), max_mtime, head


def _clear_wal(path: Path) -> None:
    for suffix in ("-wal", "-shm"):
        sidecar = Path(str(path) + suffix)
        if sidecar.exists():
            sidecar.unlink()


def rebuild(root: Path) -> dict:
    require_fts5()
    target = index_path(root)
    with lock(root / DIR_RUNTIME / DIR_LOCKS / "index.lock"):
        documents, max_mtime, head = _documents(root)
        target.parent.mkdir(parents=True, exist_ok=True)
        built = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds")
        handle, temp_name = tempfile.mkstemp(prefix="search-", suffix=".sqlite", dir=target.parent)
        os.close(handle)
        temporary = Path(temp_name)
        try:
            connection = sqlite3.connect(temporary)
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute(SCHEMA)
                connection.executemany(
                    INSERT,
                    [
                        (
                            item["uri"],
                            item["type"],
                            item["l0"],
                            item["l1"],
                            item["tags"],
                            item["content"],
                        )
                        for item in documents
                    ],
                )
                connection.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
                connection.executemany(
                    "INSERT INTO meta (key, value) VALUES (?, ?)",
                    [
                        ("built", built),
                        ("source_mtime", max_mtime),
                        ("ledger_head", head),
                    ],
                )
                connection.commit()
                connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            finally:
                connection.close()
            _clear_wal(temporary)
            _replace_with_retry(temporary, target)
            _clear_wal(target)
        finally:
            if temporary.exists():
                temporary.unlink()
            _clear_wal(temporary)
    return {"path": str(target), "documents": len(documents), "built": built}


def _index_is_stale(root: Path, target: Path) -> bool:
    try:
        connection = sqlite3.connect(_read_only_uri(target), uri=True)
        try:
            meta = dict(connection.execute("SELECT key, value FROM meta").fetchall())
        finally:
            connection.close()
    except sqlite3.Error:
        return True
    stored_mtime = str(meta.get("source_mtime") or "")
    stored_head = str(meta.get("ledger_head") or "")
    if not stored_mtime and not stored_head:
        return True
    live_mtime, live_head = _source_stamp(root)
    return live_mtime != stored_mtime or live_head != stored_head


def _in_scope(uri: str, scope: str) -> bool:
    if scope == CONTEXT_ROOT:
        return True
    return uri == scope or uri.startswith(scope + "/")


def _tokens(text: str) -> list[str]:
    return [token.casefold() for token in (text or "").split()]


def _match_expression(text: str) -> str:
    return " OR ".join(
        '"' + token.replace('"', '""') + '"' for token in _tokens(text) if len(token) >= TRIGRAM_MIN
    )


def _needs_file_scan(text: str) -> bool:
    tokens = _tokens(text)
    return bool(tokens) and any(len(token) < TRIGRAM_MIN for token in tokens)


def _file_scan_hits(root: Path, text: str, scope: str | None) -> list[dict]:
    from . import engine

    _tree, nodes = engine.context_tree(root)
    if scope is not None and scope != CONTEXT_ROOT:
        if not any(_in_scope(uri, scope) for uri in nodes):
            raise ValueError(f"unknown context URI '{scope}'")
    tokens = _tokens(text)
    normalised = " ".join(tokens)
    hits = []
    for uri, node in nodes.items():
        if scope is not None and not _in_scope(uri, scope):
            continue
        l0 = engine._context_l0(node)
        l1 = "\n".join(engine._context_l1_lines(node))
        score = engine._context_score(node, tokens, normalised, l0, l1)
        if score <= 0:
            continue
        hits.append(
            {
                "uri": uri,
                "score": score,
                "bm25": 0.0,
                "type": node.type,
                "l0": l0,
            }
        )
    hits.sort(key=lambda hit: (-hit["score"], hit["uri"]))
    return hits


def _score(tokens: list[str], normalised: str, l0: str, l1: str, tags: list[str]) -> int:
    l0f = l0.casefold()
    l1f = l1.casefold()
    score = 0
    if normalised and normalised in l0f:
        score += 5
    if tokens and all(token in l0f for token in tokens):
        score += 3
    score += 2 * sum(l0f.count(token) for token in tokens)
    score += sum(l1f.count(token) for token in tokens)
    if any(tag.casefold() in tokens for tag in tags):
        score += 1
    return score


def query(root: Path, text: str, scope: str | None = None) -> list[dict]:
    require_fts5()
    target = index_path(root)
    if not target.is_file():
        raise IndexMissing(f"no retrieval index at {target}; run `teamwork index rebuild` first")
    if _needs_file_scan(text):
        return _file_scan_hits(root, text, scope)
    expression = _match_expression(text)
    if not expression:
        return []
    if _index_is_stale(root, target):
        rebuild(root)
    tokens = _tokens(text)
    normalised = " ".join(tokens)
    connection = sqlite3.connect(_read_only_uri(target), uri=True)
    try:
        rows = connection.execute(
            "SELECT uri, type, l0, l1, tags, bm25(documents) FROM documents "
            "WHERE documents MATCH ?",
            (expression,),
        ).fetchall()
        scope_ok = True
        if scope is not None and scope != CONTEXT_ROOT:
            prefix = scope.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "/%"
            scope_ok = (
                connection.execute(
                    "SELECT 1 FROM documents WHERE uri = ? OR uri LIKE ? ESCAPE '\\' LIMIT 1",
                    (scope, prefix),
                ).fetchone()
                is not None
            )
    finally:
        connection.close()
    if not scope_ok:
        raise ValueError(f"unknown context URI '{scope}'")
    hits = []
    for uri, node_type, l0, l1, tags, rank in rows:
        if scope is not None and not _in_scope(uri, scope):
            continue
        score = _score(tokens, normalised, l0, l1, tags.splitlines())
        if score <= 0:
            score = 1
        hits.append(
            {
                "uri": uri,
                "score": score,
                "bm25": float(rank),
                "type": node_type,
                "l0": l0,
            }
        )
    hits.sort(key=lambda hit: (-hit["score"], hit["uri"]))
    return hits


def status(root: Path) -> dict:
    target = index_path(root)
    result = {"path": str(target), "exists": target.is_file(), "documents": 0, "built": ""}
    if not result["exists"]:
        return result
    try:
        connection = sqlite3.connect(_read_only_uri(target), uri=True)
        try:
            result["documents"] = int(
                connection.execute("SELECT count(*) FROM documents").fetchone()[0]
            )
            row = connection.execute("SELECT value FROM meta WHERE key = 'built'").fetchone()
            result["built"] = str(row[0]) if row else ""
        finally:
            connection.close()
    except sqlite3.Error:
        return result
    return result
